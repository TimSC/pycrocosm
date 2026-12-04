for (const button of document.querySelectorAll('[data-webauthn-options]')) {
    button.addEventListener('click', async () => {
        const form = button.form;
        const status = form.querySelector('[data-webauthn-status]');
        const create = button.dataset.webauthnCreate;
        const passwordless = button.hasAttribute('data-webauthn-passwordless');
        const action = passwordless ? 'passwordless' : button.dataset.webauthnAction;
        const parseOptions = create
            ? window.PublicKeyCredential?.parseCreationOptionsFromJSON
            : window.PublicKeyCredential?.parseRequestOptionsFromJSON;

        if (!parseOptions || !window.PublicKeyCredential.prototype.toJSON) {
            status.textContent = 'This browser does not support security keys and passkeys on this page.';
            return;
        }
        if (!(passwordless ? form.elements.username.reportValidity() : form.reportValidity())) {
            return;
        }

        const buttons = form.querySelectorAll('button, input[type=submit]');
        buttons.forEach(control => { control.disabled = true; });
        status.textContent = 'Waiting for your security key or passkey…';

        try {
            const data = new FormData(form);
            data.delete('recovery_code');
            if (create || action) {
                data.set('action', create || action);
            }
            if (passwordless) {
                data.delete('password');
            }
            const response = await fetch(button.dataset.webauthnOptions, {
                method: 'POST',
                body: data,
                credentials: 'same-origin',
            });
            if (!response.ok) {
                status.textContent = response.status === 429
                    ? 'Too many attempts. Wait a minute and try again.'
                    : 'Could not start verification. Check your credentials and try again.';
                return;
            }
            const publicKey = parseOptions.call(window.PublicKeyCredential, await response.json());
            const credential = await (create
                ? navigator.credentials.create({ publicKey })
                : navigator.credentials.get({ publicKey }));

            form.elements.webauthn_response.value = JSON.stringify(credential.toJSON());
            if (form.elements.recovery_code) {
                form.elements.recovery_code.value = '';
            }
            if (create || action) {
                const input = document.createElement('input');
                input.type = 'hidden';
                input.name = passwordless ? 'passwordless' : 'action';
                input.value = passwordless ? '1' : (create ? 'register' : action);
                form.append(input);
            }

            const password = form.elements.password;
            if (passwordless) {
                password.value = '';
                password.required = false;
            }
            form.requestSubmit();
        } catch {
            status.textContent = 'The security key or passkey could not be verified. Try again.';
        } finally {
            buttons.forEach(control => { control.disabled = false; });
        }
    });
    button.disabled = false;
}
