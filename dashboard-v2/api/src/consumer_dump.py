import hashlib
import hmac
import io
import os
from threading import BoundedSemaphore

import gspread
import xlsxwriter
from fastapi import HTTPException, Response
from pydantic import BaseModel, SecretStr

from src.data_sources.consumer_voice import ConsumerVoiceRepository


class DumpCredentials(BaseModel):
    password: SecretStr


_slots = BoundedSemaphore(2)


def download_dump(credentials: DumpCredentials):
    if not _slots.acquire(blocking=False):
        raise HTTPException(429, "Please retry shortly.")
    try:
        password = credentials.password.get_secret_value().encode()
        digest = hashlib.pbkdf2_hmac("sha256", password, bytes.fromhex("28cebd7a4520b22ba03397ca219ee8fe"), 600000)
        if not hmac.compare_digest(digest.hex(), "a6610036b765699d8e810ab68170de79f6f0b6b288251453022934697d10d46c"):
            raise HTTPException(403, "Incorrect password.")
        try:
            client = gspread.authorize(ConsumerVoiceRepository._credentials())
            sheet = client.open_by_key(os.getenv("CONSUMER_VOICE_GOOGLE_SHEET_ID", "1g0dDuowGUAGYiuIzG8dlKrvnruqMxaYUw_JfURCY0qU"))
            tab = sheet.worksheet(os.getenv("CONSUMER_VOICE_WORKSHEET", "Consumer_voice_dump"))
            rows = tab.get("A:X", value_render_option="UNFORMATTED_VALUE", date_time_render_option="FORMATTED_STRING")
            if not rows or rows[0][22:24] != ["sales_order_id", "review_id"]:
                raise ValueError("Unexpected sheet schema")
        except Exception:
            raise HTTPException(503, "Dump unavailable.") from None
        output = io.BytesIO()
        with xlsxwriter.Workbook(output, {"in_memory": True, "strings_to_urls": False, "strings_to_formulas": False}) as book:
            page = book.add_worksheet("Consumer_voice_dump")
            page.freeze_panes(1, 0)
            page.set_column(0, 23, 19)
            page.set_column(4, 4, 36)
            page.set_column(12, 12, 55)
            page.autofilter(0, 0, len(rows) - 1, 23)
            for i, row in enumerate(rows):
                for j, value in enumerate(row):
                    if j in (2, 3, 22, 23):
                        page.write_string(i, j, str(value))
                    else:
                        page.write(i, j, value)
        return Response(output.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": "attachment; filename=Consumer_voice_dump.xlsx", "Cache-Control": "no-store"})
    finally:
        _slots.release()

