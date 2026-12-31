from dataclasses import dataclass
from typing import Any

BUTTONS_PER_ROW = 2


@dataclass(frozen=True)
class Button:
    label: str
    data: str


@dataclass(frozen=True)
class Reply:
    """What the bot answers: a new message, or an edited one."""

    text: str
    buttons: tuple[Button, ...] = ()
    force_reply: bool = False
    edited_message_id: int | None = None

    def to_payload(self, chat_id: str) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "method": "sendMessage",
            "chat_id": chat_id,
            "text": self.text,
            "link_preview_options": {"is_disabled": True},
        }
        if self.edited_message_id is not None:
            payload["method"] = "editMessageText"
            payload["message_id"] = self.edited_message_id
        if self.buttons:
            payload["reply_markup"] = {"inline_keyboard": self._rows()}
        elif self.force_reply:
            payload["reply_markup"] = {"force_reply": True}
        return payload

    def _rows(self) -> list[list[dict[str, str]]]:
        keys = [
            {"text": button.label, "callback_data": button.data}
            for button in self.buttons
        ]
        return [
            keys[start : start + BUTTONS_PER_ROW]
            for start in range(0, len(keys), BUTTONS_PER_ROW)
        ]
