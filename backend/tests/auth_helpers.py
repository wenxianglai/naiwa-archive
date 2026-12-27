from secrets import token_hex, token_urlsafe

USERNAME = token_hex(6)
PASSWORD = token_urlsafe(10)
NEW = token_urlsafe(10)


async def signup(client, **extra):
    response = await client.post("auth/register", json={
        "username": USERNAME, "password": PASSWORD, **extra,
    })
    assert response.status_code == 200
    return response.json()
