import os

import uvicorn


def main() -> None:
    host = os.environ.get("LOKAAL_AUTO_HOST", "0.0.0.0")
    port = int(os.environ.get("LOKAAL_AUTO_PORT", "8788"))
    uvicorn.run("app.main:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    main()
