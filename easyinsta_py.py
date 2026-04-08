from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Any
import json
import threading
import time

from instagrapi import Client
from instagrapi.types import UserShort, DirectThread, DirectMessage


@dataclass
class SimpleUser:
    id: int
    username: str
    full_name: str | None = None


@dataclass
class SimpleMessage:
    id: str
    thread_id: str
    user_id: int
    text: str | None
    timestamp: int 


class EasyInstaPy:
    """
    Упрощённая обёртка над instagrapi.Client в духе EasyInsta.

    Основная логика логина:
    1) Если есть session_file и он рабочий -> используем его.
    2) Иначе, если есть sessionid (из аргумента или meta-файла) -> логин по sessionid.
    3) Иначе логин по логину/паролю -> сохраняем settings + meta (cookies + sessionid).
    """

    def __init__(self, session_path: str, proxy: str | None = None):
        self.session_path = Path(session_path)
        self.meta_path = Path(str(self.session_path) + ".meta.json")

        self.cl = Client()
        if proxy:
            self.cl.set_proxy(proxy)

        self._listener_thread: Optional[threading.Thread] = None
        self._listener_stop = threading.Event()
        self._last_message_ts: int = 0
        self._own_user_id: Optional[int] = None


    def login(
        self,
        username: str | None = None,
        password: str | None = None,
        sessionid: str | None = None,
        force_relogin: bool = False,
    ) -> None:
        """
        Универсальный логин:

        - Сначала пробует загрузить готовый session_file (если не force_relogin).
        - Если не вышло, пробует sessionid (из аргумента или meta-файла).
        - Если и это не вышло, логинится по username/password.
        """

        if self.session_path.exists() and not force_relogin:
            try:
                self.cl.load_settings(self.session_path)
                self.cl.get_timeline_feed()  
                self._own_user_id = self.cl.user_id
                print(f"[EasyInstaPy] Logged in via session cache (settings) as user_id={self._own_user_id}")
                return
            except Exception as e:
                print(f"[EasyInstaPy] Session settings invalid, will try sessionid or password-login: {e}")

        if not force_relogin:
            if sessionid is None:
                if self.meta_path.exists():
                    try:
                        meta = json.loads(self.meta_path.read_text(encoding="utf-8"))
                        sessionid = meta.get("sessionid") or meta.get("authorization_data", {}).get("sessionid")
                    except Exception as e:
                        print(f"[EasyInstaPy] Failed to read meta file {self.meta_path}: {e}")

            if sessionid:
                try:
                    self.cl.login_by_sessionid(sessionid)
                    self.cl.dump_settings(self.session_path)
                    self._own_user_id = self.cl.user_id
                    self._save_session_meta()
                    print(f"[EasyInstaPy] Logged in via sessionid and saved session for user_id={self._own_user_id}")
                    return
                except Exception as e:
                    print(f"[EasyInstaPy] Login via sessionid failed, will try password-login: {e}")

        if not username or not password:
            raise ValueError(
                "Не удалось войти по session/settings, а username/password не заданы. "
                "Укажи либо рабочий sessionid в конфиге, либо логин/пароль."
            )

        self.cl.login(username, password)
        self.cl.dump_settings(self.session_path)
        self._own_user_id = self.cl.user_id
        self._save_session_meta()
        print(f"[EasyInstaPy] Logged in with username/password and saved session for @{username}")

    def _save_session_meta(self) -> None:
        """
        Сохраняем cookies + authorization_data (включая sessionid) в отдельный .meta.json файл.
        """
        try:
            settings = self.cl.get_settings()
            auth = settings.get("authorization_data", {})
            cookies = settings.get("cookies", {})
            data = {
                "user_id": self.cl.user_id,
                "authorization_data": auth,
                "cookies": cookies,
                "sessionid": auth.get("sessionid"),
            }
            self.meta_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as e:
            print(f"[EasyInstaPy] Failed to save session meta: {e}")

    def get_profile(self, username: str) -> Dict[str, Any]:
        user = self.cl.user_info_by_username(username)
        return {
            "id": user.pk,
            "username": user.username,
            "full_name": user.full_name,
            "is_private": user.is_private,
            "is_business": user.is_business,
            "biography": user.biography,
            "followers_count": user.follower_count,
            "following_count": user.following_count,
        }

    def follow(self, username: str) -> bool:
        user_id = self.cl.user_id_from_username(username)
        return self.cl.user_follow(user_id)

    def unfollow(self, username: str) -> bool:
        user_id = self.cl.user_id_from_username(username)
        return self.cl.user_unfollow(user_id)

    def get_followers(self, username: str, amount: int = 0) -> List[SimpleUser]:
        user_id = self.cl.user_id_from_username(username)
        data: Dict[int, UserShort] = self.cl.user_followers(user_id, amount=amount)
        return [
            SimpleUser(id=uid, username=u.username, full_name=u.full_name)
            for uid, u in data.items()
        ]

    def get_following(self, username: str, amount: int = 0) -> List[SimpleUser]:
        user_id = self.cl.user_id_from_username(username)
        data: Dict[int, UserShort] = self.cl.user_following(user_id, amount=amount)
        return [
            SimpleUser(id=uid, username=u.username, full_name=u.full_name)
            for uid, u in data.items()
        ]

    def send_message(self, username: str, text: str) -> DirectMessage:
        user_id = self.cl.user_id_from_username(username)
        return self.cl.direct_send(text=text, user_ids=[user_id])

    def get_threads(self, limit: int = 20) -> List[DirectThread]:
        return self.cl.direct_threads(amount=limit)

    def get_messages_from_thread(self, thread_id: str, limit: int = 20) -> List[SimpleMessage]:
        messages = self.cl.direct_messages(thread_id, amount=limit)
        simplified: List[SimpleMessage] = []
        for msg in messages:
            simplified.append(
                SimpleMessage(
                    id=str(msg.id),
                    thread_id=str(thread_id),
                    user_id=msg.user_id,
                    text=getattr(msg, "text", None),
                    timestamp=int(msg.timestamp.timestamp()),
                )
            )
        return simplified

    def delete_message(self, thread_id: str, message_id: str) -> None:
        raise NotImplementedError("delete_message нужно допилить под текущую версию instagrapi")

    def start_direct_listener(
        self,
        callback: Callable[[SimpleMessage], None],
        poll_interval: int = 10,
    ) -> None:
        """
        Стартует поток, который каждые poll_interval секунд
        опрашивает директ и вызывает callback на НОВЫЕ входящие сообщения.
        Старые сообщения (до старта листенера) игнорируются.
        """

        if self._listener_thread and self._listener_thread.is_alive():
            raise RuntimeError("Listener already running")

        self._listener_stop.clear()
        # ВАЖНО: считаем "точку старта" — все сообщения до этого времени игнорируем
        self._last_message_ts = int(time.time())

        def _loop():
            print("[EasyInstaPy] Direct listener started")
            while not self._listener_stop.is_set():
                try:
                    threads = self.cl.direct_threads(amount=10)
                    for thread in threads:
                        for msg in thread.messages:
                            if not hasattr(msg, "timestamp"):
                                continue

                            if self._own_user_id and msg.user_id == self._own_user_id:
                                continue

                            ts = int(msg.timestamp.timestamp())
                            if ts <= self._last_message_ts:
                                continue
                            self._last_message_ts = max(self._last_message_ts, ts)

                            simple = SimpleMessage(
                                id=str(msg.id),
                                thread_id=str(thread.id),
                                user_id=msg.user_id,
                                text=getattr(msg, "text", None),
                                timestamp=ts,
                            )
                            callback(simple)
                except Exception as e:
                    print(f"[EasyInstaPy] Listener error: {e}")
                time.sleep(poll_interval)
            print("[EasyInstaPy] Direct listener stopped")


        self._listener_thread = threading.Thread(target=_loop, daemon=True)
        self._listener_thread.start()

    def stop_direct_listener(self) -> None:
        self._listener_stop.set()
        if self._listener_thread:
            self._listener_thread.join(timeout=5)

    def list_follow_requests(self):
        raise NotImplementedError("Нужно реализовывать через внутренности instagrapi/private API")

    def approve_follow_request(self, user_id: int) -> bool:
        raise NotImplementedError("Нужно реализовывать через внутренности instagrapi/private API")

    def ignore_follow_request(self, user_id: int) -> bool:
        raise NotImplementedError("Нужно реализовывать через внутренности instagrapi/private API")
