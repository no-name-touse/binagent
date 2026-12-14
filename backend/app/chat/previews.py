"""Small private display derivatives; original images are never modified."""

import io

from PIL import Image, ImageOps
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import ChatAttachment

MAX_PREVIEW_BYTES = 256 * 1024


def make_preview(data: bytes) -> bytes:
    with Image.open(io.BytesIO(data)) as source:
        # Draft before full decode when supported (JPEG), then bound dimensions.
        source.draft("RGB", (768, 768))
        image = ImageOps.exif_transpose(source)
        image.thumbnail((768, 768), Image.Resampling.LANCZOS)
        if "A" in image.getbands() or "transparency" in image.info:
            alpha = image.convert("RGBA")
            rgb = Image.new("RGB", image.size, "white")
            rgb.paste(alpha, mask=alpha.getchannel("A"))
        else:
            rgb = image.convert("RGB")
        # Start from fresh pixels so EXIF and other source metadata are discarded.
        clean = Image.new("RGB", rgb.size)
        clean.paste(rgb)
        for quality in (78, 65, 50):
            output = io.BytesIO()
            clean.save(output, "JPEG", quality=quality)
            if output.tell() <= MAX_PREVIEW_BYTES:
                return output.getvalue()
        clean.thumbnail((512, 512), Image.Resampling.LANCZOS)
        output = io.BytesIO()
        clean.save(output, "JPEG", quality=50)
        if output.tell() > MAX_PREVIEW_BYTES:
            raise ValueError("Preview exceeds byte limit")
        return output.getvalue()


def backfill_previews(engine) -> int:
    """Process one missing row at a time; safe to rerun and never rewrites originals."""
    count = 0
    while True:
        with Session(engine) as db:
            row = db.execute(
                select(ChatAttachment.id, ChatAttachment.data)
                .where(ChatAttachment.preview_data.is_(None))
                .order_by(ChatAttachment.id)
                .limit(1)
            ).first()
        if row is None:
            return count
        attachment_id, data = row
        preview = make_preview(data)
        with Session(engine) as db:
            result = db.execute(
                update(ChatAttachment)
                .where(ChatAttachment.id == attachment_id, ChatAttachment.preview_data.is_(None))
                .values(preview_data=preview)
            )
            db.commit()
            count += result.rowcount
