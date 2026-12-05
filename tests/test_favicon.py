import unittest

import httpx
import app


class FaviconRouteTests(unittest.IsolatedAsyncioTestCase):
    async def test_favicon_returns_no_content_without_404(self):
        transport = httpx.ASGITransport(app=app.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/favicon.ico")
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.content, b"")


if __name__ == "__main__":
    unittest.main()
