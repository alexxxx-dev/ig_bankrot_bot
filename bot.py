import json
import logging
from logging.handlers import RotatingFileHandler
import random
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, List

import requests

from easyinsta_py import EasyInstaPy, SimpleMessage

CONFIG_PATH = Path("config.json")


MESSAGES = [
    "Добрый день! Видел вашу историю с финансами. Если хотите обсудить варианты решения — напишите, консультация бесплатная.",
    "Здравствуйте! Заметил ваш комментарий под рилсом о банкротстве. Если нужна помощь или просто совет — могу подсказать варианты, бесплатно.",
    "Привет! Понимаю, как тяжело разбираться с долгами. Если хотите, могу бесплатно подсказать, какие есть варианты законного списания долгов.",
]


def setup_logging():
    logs_dir = Path("logs")
    logs_dir.mkdir(parents=True, exist_ok=True)

    log_file = logs_dir / "bot.log"

    handler = RotatingFileHandler(
        log_file, maxBytes=1_000_000, backupCount=5, encoding="utf-8"
    )

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[handler, logging.StreamHandler()],
    )

    logging.info("Логирование инициализировано")


def load_config() -> Dict[str, Any]:
    with CONFIG_PATH.open(encoding="utf-8") as f:
        return json.load(f)


def load_usernames(path: str) -> List[str]:
    p = Path(path)
    if not p.exists():
        logging.warning(f"Файл с юзернеймами не найден: {p}")
        return []
    usernames: List[str] = []
    with p.open(encoding="utf-8") as f:
        for line in f:
            name = line.strip()
            if name:
                usernames.append(name)
    return usernames


def load_progress(path: Path) -> int:
    if not path.exists():
        return -1
    try:
        with path.open(encoding="utf-8") as f:
            data = json.load(f)
        return int(data.get("last_index", -1))
    except Exception as e:
        logging.error(f"Не удалось прочитать прогресс из {path}: {e}")
        return -1


def save_progress(path: Path, index: int) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as f:
            json.dump({"last_index": index}, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logging.error(f"Не удалось сохранить прогресс в {path}: {e}")


def send_telegram_notification(telegram_cfg: Dict[str, Any], text: str) -> None:
    if not telegram_cfg.get("enabled", False):
        return
    token = telegram_cfg.get("bot_token")
    raw_chat_id = telegram_cfg.get("chat_id")

    if not token or raw_chat_id is None:
        logging.warning("Telegram включён, но bot_token или chat_id не заданы")
        return

    chat_ids: List[Any] = []

    if isinstance(raw_chat_id, (list, tuple)):
        chat_ids = list(raw_chat_id)
    elif isinstance(raw_chat_id, str) and "," in raw_chat_id:
        chat_ids = [cid.strip() for cid in raw_chat_id.split(",") if cid.strip()]
    else:
        chat_ids = [raw_chat_id]

    url = f"https://api.telegram.org/bot{token}/sendMessage"

    for cid in chat_ids:
        payload = {
            "chat_id": cid,
            "text": text,
            "parse_mode": "HTML",
        }
        try:
            resp = requests.post(url, json=payload, timeout=10)
            if not resp.ok:
                logging.error(
                    f"Ошибка отправки уведомления в Telegram (chat_id={cid}): "
                    f"{resp.status_code} {resp.text}"
                )
        except Exception as e:
            logging.error(f"Ошибка отправки уведомления в Telegram (chat_id={cid}): {e}")


def make_message_callback(
    account_number: int,
    account_username: str,
    client: EasyInstaPy,
    telegram_cfg: Dict[str, Any],
):
    """Callback для входящих сообщений в Direct."""
    user_cache: Dict[int, str] = {}

    def callback(msg: SimpleMessage):
        from_id = msg.user_id
        if from_id in user_cache:
            from_username = user_cache[from_id]
        else:
            try:
                ui = client.cl.user_info(from_id)
                from_username = ui.username
            except Exception:
                from_username = f"id_{from_id}"
            user_cache[from_id] = from_username

        ts_str = datetime.fromtimestamp(msg.timestamp).strftime("%Y-%m-%d %H:%M:%S")

        console_text = (
            f"[{ts_str}] Аккаунт №{account_number} @{account_username}\n"
            f"От: @{from_username}\n"
            f"Сообщение: {msg.text!r}\n"
            f"{'-' * 40}"
        )
        print(console_text)
        logging.info(
            f"Входящее сообщение: аккаунт №{account_number} @{account_username}, "
            f"от @{from_username}: {msg.text!r}"
        )

        tg_text = (
            "<b>Новое сообщение в Instagram</b>\n"
            f"Аккаунт №{account_number} @{account_username}\n"
            f"От: @{from_username}\n"
            f"Время: {ts_str}\n"
            f"Сообщение: {msg.text}"
        )
        send_telegram_notification(telegram_cfg, tg_text)

    return callback


def main():
    setup_logging()
    config = load_config()

    session_dir = Path(config.get("session_dir", "sessions"))
    session_dir.mkdir(parents=True, exist_ok=True)

    accounts_cfg = config.get("accounts", [])
    listener_cfg = config.get("direct_listener", {})
    poll_interval = int(listener_cfg.get("poll_interval", 20))
    listener_enabled = bool(listener_cfg.get("enabled", True))

    telegram_cfg = config.get("telegram", {})

    usernames_file = config.get("output_usernames_file", "data/usernames.txt")
    usernames = load_usernames(usernames_file)
    logging.info(f"Загружено {len(usernames)} username из {usernames_file}")

    progress_path = Path(config.get("progress_file", "data/progress.json"))
    last_index = load_progress(progress_path)
    start_index = last_index + 1
    if start_index < 0:
        start_index = 0
    if start_index >= len(usernames):
        logging.info("Все юзернеймы уже обработаны согласно прогрессу.")
    else:
        logging.info(
            f"Продолжаем с индекса {start_index} "
            f"(username={usernames[start_index]!r})"
        )

    clients: List[EasyInstaPy] = []

    for acc in accounts_cfg:
        number = acc["number"]
        username = acc["username"]
        password = acc.get("password") or None
        session_file = acc.get("session_file") or f"sessions/account{number}.json"
        proxy = acc.get("proxy") 
        sessionid = acc.get("sessionid")

        client = EasyInstaPy(session_path=session_file, proxy=proxy)
        logging.info(
            f"Инициализация аккаунта №{number} @{username} "
            f"сессия={session_file}, прокси={proxy or 'без прокси'}"
        )

        try:
            client.login(username=username, password=password, sessionid=sessionid)
        except Exception as e:
            logging.error(f"Ошибка логина аккаунта №{number} @{username}: {e}")
            return

        clients.append(client)

        if listener_enabled:
            cb = make_message_callback(number, username, client, telegram_cfg)
            client.start_direct_listener(callback=cb, poll_interval=poll_interval)

    if not clients:
        logging.error("Нет ни одного аккаунта в config.json")
        return

    sender_client = clients[0]
    sender_cfg = accounts_cfg[0]
    logging.info(
        f"Рассылка будет идти с аккаунта №{sender_cfg['number']} @{sender_cfg['username']}"
    )

    # Основной цикл рассылки
    for idx in range(start_index, len(usernames)):
        username = usernames[idx]
        msg_text = random.choice(MESSAGES)
        try:
            sender_client.send_message(username, msg_text)
            logging.info(f"DM отправлен -> idx={idx}, username=@{username}")
            save_progress(progress_path, idx)
        except Exception as e:
            logging.error(
                f"Ошибка при отправке DM idx={idx}, username=@{username}: {e}"
            )
        
        time.sleep(random.uniform(20, 40))

    logging.info("Рассылка завершена. Листенеры продолжают работать (если включены).")
    logging.info("Нажми Ctrl+C, чтобы остановить.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        logging.info("Остановка по Ctrl+C")
