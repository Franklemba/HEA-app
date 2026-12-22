def execute():
	"""Scans move from the shared HEA Team to a Drive team that only Registry belongs to."""
	from hea.registry.drive import setup_registry_team
	setup_registry_team()
