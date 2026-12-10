import httpx

from app.main import create_app


async def test_builtin_api_docs_are_served_without_an_application_home_page() -> None:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app()), base_url="http://testserver"
    ) as client:
        assert (await client.get("/")).status_code == 404

        docs = await client.get("/docs")
        assert docs.status_code == 200
        assert "Swagger UI" in docs.text

        schema = await client.get("/openapi.json")
        assert schema.status_code == 200
        assert "cache-control" not in schema.headers
        assert schema.json()["info"]["title"] == "DaySpace API"
