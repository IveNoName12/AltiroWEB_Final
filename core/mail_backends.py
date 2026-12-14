import json
import logging
import urllib.error
import urllib.request
from email.utils import parseaddr

from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend

logger = logging.getLogger(__name__)


class MailtrapAPIEmailBackend(BaseEmailBackend):
    """Backend de correo para Mailtrap Sending / Sandbox API configurado desde settings.py."""

    def __init__(self, fail_silently=False, **kwargs):
        super().__init__(fail_silently=fail_silently, **kwargs)
        self.api_token = getattr(settings, "MAILTRAP_API_TOKEN", "")
        self.inbox_id = getattr(settings, "MAILTRAP_INBOX_ID", "")
        self.use_sandbox = getattr(settings, "MAILTRAP_USE_SANDBOX", True)
        self.api_url = getattr(settings, "MAILTRAP_API_URL", "")
        self.timeout = int(getattr(settings, "MAILTRAP_TIMEOUT", 10))

    def _resolve_url(self) -> str:
        if self.api_url:
            return self.api_url
        if self.use_sandbox and self.inbox_id:
            return f"https://sandbox.api.mailtrap.io/api/send/{self.inbox_id}"
        return "https://send.api.mailtrap.io/api/send"

    def _build_payload(self, email_message) -> dict:
        from_name, from_email = parseaddr(
            email_message.from_email or getattr(settings, "DEFAULT_FROM_EMAIL", "no-reply@altiro.cl")
        )
        sender = {"email": from_email or "no-reply@altiro.cl"}
        if from_name:
            sender["name"] = from_name

        to_list = []
        for recipient in email_message.to or []:
            r_name, r_email = parseaddr(recipient)
            if r_email:
                entry = {"email": r_email}
                if r_name:
                    entry["name"] = r_name
                to_list.append(entry)

        html_body = None
        for alt_content, mimetype in getattr(email_message, "alternatives", []):
            if mimetype == "text/html":
                html_body = alt_content
                break

        payload = {
            "from": sender,
            "to": to_list,
            "subject": email_message.subject or "",
            "text": email_message.body or "",
        }
        if html_body:
            payload["html"] = html_body
        return payload

    def send_messages(self, email_messages):
        if not email_messages:
            return 0

        if not self.api_token:
            msg = (
                "MAILTRAP_API_TOKEN no configurado en .env / entorno; "
                "el correo se registró en CorreoBuzon sin envío HTTP."
            )
            if not self.fail_silently:
                raise RuntimeError(msg)
            logger.warning(msg)
            return 0

        if self.use_sandbox and not self.inbox_id and not self.api_url:
            msg = "MAILTRAP_INBOX_ID requerido cuando MAILTRAP_USE_SANDBOX=True."
            if not self.fail_silently:
                raise RuntimeError(msg)
            logger.warning(msg)
            return 0

        url = self._resolve_url()
        sent_count = 0

        for email_message in email_messages:
            payload = self._build_payload(email_message)
            if not payload["to"]:
                continue

            data = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(
                url,
                data=data,
                method="POST",
                headers={
                    "Authorization": f"Bearer {self.api_token}",
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
            )
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    if 200 <= resp.status < 300:
                        sent_count += 1
                    else:
                        raise RuntimeError(f"Mailtrap API respondió estado {resp.status}")
            except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, RuntimeError) as exc:
                logger.error("Error enviando correo vía Mailtrap API (%s): %s", url, exc)
                if not self.fail_silently:
                    raise

        return sent_count
