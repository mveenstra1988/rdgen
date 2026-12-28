import os

import uvicorn

from app.paths import ensure_tool_path
from app.port import choose_port


def main() -> None:
    ensure_tool_path()
    host = os.environ.get("LOKAAL_AUTO_HOST", "0.0.0.0")
    action, port = choose_port()
    if action == "reuse":
        print(f"VIT AI system draait al: http://127.0.0.1:{port}", flush=True)
        return
    os.environ["LOKAAL_AUTO_PORT"] = str(port)
    print(f"VIT AI system: http://127.0.0.1:{port}", flush=True)
    uvicorn.run("app.main:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    main()
