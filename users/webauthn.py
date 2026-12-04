import time
from urllib.parse import urlsplit

from django.conf import settings
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import (
    base64url_to_bytes,
    bytes_to_base64url,
    parse_authentication_credential_json,
    parse_registration_credential_json,
)
from webauthn.helpers.parse_client_data_json import parse_client_data_json
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (
    AuthenticatorAttachment,
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    PublicKeyCredentialHint,
    ResidentKeyRequirement,
)

from .models import SecondFactor, WebAuthnChallenge


def relying_party(request):
    origin = settings.WEBAUTHN_ORIGIN
    url = urlsplit(origin)
    if (
        url.hostname
        and not url.path
        and (url.scheme == 'https' or (url.scheme == 'http' and url.hostname == 'localhost'))
        and request.build_absolute_uri('/').rstrip('/') == origin
    ):
        return url.hostname, origin
    return None


def issue_options(request, user, rp_id, purpose, *, device=None, hardware=False):
    if purpose == 'register':
        selection = AuthenticatorSelectionCriteria(
            authenticator_attachment=AuthenticatorAttachment.CROSS_PLATFORM if hardware else None,
            resident_key=ResidentKeyRequirement.DISCOURAGED if hardware else ResidentKeyRequirement.REQUIRED,
        )
        options = generate_registration_options(
            rp_id=rp_id, rp_name='Pycrocosm', user_name=user.get_username(),
            user_id=str(user.pk).encode('ascii'), authenticator_selection=selection,
            hints=[PublicKeyCredentialHint.SECURITY_KEY] if hardware else None,
        )
    else:
        options = generate_authentication_options(
            rp_id=rp_id, allow_credentials=[PublicKeyCredentialDescriptor(id=bytes(device.credential_id))],
        )

    value = bytes_to_base64url(options.challenge)
    WebAuthnChallenge.objects.update_or_create(user=user, defaults={'value': value})
    request.session['webauthn_challenge'] = {
        'user': user.pk, 'purpose': purpose, 'value': value, 'expires': int(time.time()) + 300,
    }
    return options


def consume_challenge(request, user, purpose):
    challenge = request.session.pop('webauthn_challenge', None)
    if (
        not challenge or challenge['user'] != user.pk or challenge['purpose'] != purpose
        or challenge['expires'] <= time.time()
    ):
        return None
    deleted, _ = WebAuthnChallenge.objects.filter(user=user, value=challenge['value']).delete()
    if deleted:
        return base64url_to_bytes(challenge['value'])
    return None


def register(request, user, response):
    rp = relying_party(request)
    challenge = consume_challenge(request, user, 'register')
    if not rp or not challenge or not response:
        return False
    try:
        parsed = parse_registration_credential_json(response)
        if parse_client_data_json(parsed.response.client_data_json).cross_origin:
            return False
        credential = verify_registration_response(
            credential=parsed, expected_challenge=challenge,
            expected_rp_id=rp[0], expected_origin=rp[1],
        )
    except (WebAuthnException, ValueError, TypeError):
        return False

    _, created = SecondFactor.objects.get_or_create(user=user, defaults={
        'method': SecondFactor.Method.WEBAUTHN,
        'credential_id': credential.credential_id,
        'public_key': credential.credential_public_key,
        'sign_count': credential.sign_count,
    })
    return created


def verify(request, device, response, purpose):
    if not response:
        return False
    rp = relying_party(request)
    challenge = consume_challenge(request, device.user, purpose)
    if not rp or not challenge:
        return False
    try:
        parsed = parse_authentication_credential_json(response)
        if (
            parsed.raw_id != bytes(device.credential_id)
            or parsed.response.user_handle not in (None, str(device.user_id).encode('ascii'))
            or parse_client_data_json(parsed.response.client_data_json).cross_origin
        ):
            return False
        credential = verify_authentication_response(
            credential=parsed, expected_challenge=challenge,
            expected_rp_id=rp[0], expected_origin=rp[1],
            credential_public_key=bytes(device.public_key),
            credential_current_sign_count=device.sign_count,
        )
    except (WebAuthnException, ValueError, TypeError):
        return False
    device.sign_count = credential.new_sign_count
    device.save(update_fields=['sign_count'])
    return True
