"""Cloudflare Workers entrypoint for the protected Emberbound application."""

from workers import WorkerEntrypoint

from emberbound.cloud_api import serve


class Default(WorkerEntrypoint):
    async def fetch(self, request):
        return await serve(request, self.env)
