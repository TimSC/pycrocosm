"""Create the map tables in an empty map database.

Run inside the web container, after the database itself exists with the
postgis and postgis_topology extensions:

    python3 .circleci/init_map_db.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pycrocosm.settings")

import django

django.setup()

from django.conf import settings
import pgmap
from pycrocosm.mapdb import make_connection_string


def check(ok, error, step):
	if not ok:
		sys.exit("{} failed: {}".format(step, error.errStr))


def main():
	db = settings.MAP_DATABASE
	m = pgmap.PgMap(make_connection_string(), str(db["PREFIX"]), str(db["PREFIX_MOD"]),
		str(db["PREFIX_MOD"]), str(db["PREFIX_TEST"]))
	if not m.Ready():
		sys.exit("Could not open the map database")

	admin = m.GetAdmin()
	error = pgmap.PgMapError()
	try:
		check(admin.CreateMapTables(1, 0, True, error), error, "CreateMapTables")
		check(admin.CreateMapIndices(1, error), error, "CreateMapIndices")
		check(admin.RefreshMapIds(1, error), error, "RefreshMapIds")
		check(admin.RefreshMaxChangesetUid(1, error), error, "RefreshMaxChangesetUid")
		admin.Commit()
	except BaseException:
		admin.Abort()
		raise
	print("Map database ready")


if __name__ == "__main__":
	main()
