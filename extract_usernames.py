import json
from pathlib import Path

CONFIG_PATH = Path("config.json")


def load_config():
    with CONFIG_PATH.open(encoding="utf-8") as f:
        return json.load(f)


def extract_usernames():
    config = load_config()
    input_path = Path(config["input_comments_file"])
    output_path = Path(config["output_usernames_file"])

    with input_path.open(encoding="utf-8") as f:
        data = json.load(f)

    comments = data.get("comments", [])
    usernames = {c.get("username", "").strip() for c in comments if c.get("username")}
    usernames = {u for u in usernames if u}

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as f:
        for username in sorted(usernames):
            f.write(username + "\n")

    print(f"Собрал {len(usernames)} уникальных username в {output_path}")


if __name__ == "__main__":
    extract_usernames()
