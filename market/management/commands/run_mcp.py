from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Expose public prediction markets to MCP clients with stdio or local Streamable HTTP."
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument("--transport", choices=("stdio", "streamable-http"), default="stdio")
        parser.add_argument("--port", type=int, default=8765)

    def handle(self, *args, **options):
        try:
            from market.public_mcp import build_server
        except ModuleNotFoundError as exc:
            if exc.name != "mcp":
                raise
            raise CommandError("Install requirements-mcp.txt before starting MCP.") from exc
        port = options["port"]
        if not 1 <= port <= 65535:
            raise CommandError("Port must be between 1 and 65535.")
        server = build_server()
        server.settings.port = port
        server.run(transport=options["transport"])
