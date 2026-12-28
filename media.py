import os
import uuid
from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError
from flask import current_app


class InvalidImageError(ValueError):
    pass


class InvalidAudioError(ValueError):
    pass


def save_image(upload, category, square=False):
    if upload is None or not upload.filename:
        raise InvalidImageError("Choose an image to upload.")

    try:
        upload.stream.seek(0)
        if upload.stream.seek(0, os.SEEK_END) > current_app.config["MAX_IMAGE_SIZE_BYTES"]:
            raise InvalidImageError("Choose an image smaller than 25 MB.")
        upload.stream.seek(0)
        with Image.open(upload.stream) as source:
            if source.format not in current_app.config["ALLOWED_IMAGE_FORMATS"]:
                raise InvalidImageError("Upload a JPEG, PNG, or WebP image.")
            source.verify()
        upload.stream.seek(0)
        with Image.open(upload.stream) as source:
            if source.width * source.height > 40_000_000:
                raise InvalidImageError("Image dimensions are too large.")
            image = ImageOps.exif_transpose(source)
            image.load()
    except InvalidImageError:
        raise
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
        raise InvalidImageError("The uploaded file is not a valid image.") from error

    if square:
        image = ImageOps.fit(image, (512, 512), method=Image.Resampling.LANCZOS)
    else:
        image.thumbnail((2400, 2400), Image.Resampling.LANCZOS)

    if image.mode in {"RGBA", "LA"} or "transparency" in image.info:
        rgba = image.convert("RGBA")
        background = Image.new("RGB", rgba.size, "white")
        background.paste(rgba, mask=rgba.getchannel("A"))
        image = background
    else:
        image = image.convert("RGB")

    output = BytesIO()
    image.save(output, format="JPEG", quality=88, optimize=True)
    filename = uuid.uuid4().hex + ".jpg"
    relative_directory = os.path.join("uploads", category)
    upload_root = os.path.abspath(os.path.join(current_app.root_path, current_app.config["UPLOAD_FOLDER"]))
    destination_directory = os.path.join(upload_root, category)
    os.makedirs(destination_directory, exist_ok=True)
    with open(os.path.join(destination_directory, filename), "wb") as saved_file:
        saved_file.write(output.getvalue())

    return "/" + os.path.join("static", relative_directory, filename).replace(os.sep, "/")


def save_audio(upload):
    if upload is None or not upload.filename:
        raise InvalidAudioError("Choose a voice recording to upload.")

    extension_by_type = {
        "audio/webm": ".weba",
        "audio/ogg": ".ogg",
        "audio/mp4": ".m4a",
        "audio/mpeg": ".mp3",
        "audio/wav": ".wav",
        "audio/x-wav": ".wav",
    }
    media_type = (upload.mimetype or "").lower().split(";", 1)[0].strip()
    extension = extension_by_type.get(media_type)
    if not extension:
        raise InvalidAudioError("Upload a supported voice recording.")

    upload.stream.seek(0, os.SEEK_END)
    size = upload.stream.tell()
    if size <= 0:
        raise InvalidAudioError("The voice recording is empty.")
    if size > current_app.config["MAX_AUDIO_SIZE_BYTES"]:
        raise InvalidAudioError("Choose a voice recording smaller than 25 MB.")
    upload.stream.seek(0)

    filename = uuid.uuid4().hex + extension
    relative_directory = os.path.join("uploads", "messages")
    upload_root = os.path.abspath(os.path.join(current_app.root_path, current_app.config["UPLOAD_FOLDER"]))
    destination_directory = os.path.join(upload_root, "messages")
    os.makedirs(destination_directory, exist_ok=True)
    destination = os.path.join(destination_directory, filename)
    try:
        upload.save(destination)
    except OSError:
        if os.path.isfile(destination):
            os.remove(destination)
        raise
    return "/" + os.path.join("static", relative_directory, filename).replace(os.sep, "/")


def delete_uploaded_image(url):
    if not url or not url.startswith("/static/uploads/"):
        return
    upload_root = os.path.abspath(os.path.join(current_app.root_path, current_app.config["UPLOAD_FOLDER"]))
    file_path = os.path.abspath(os.path.join(current_app.root_path, url.lstrip("/").replace("/", os.sep)))
    if os.path.commonpath((upload_root, file_path)) == upload_root and os.path.isfile(file_path):
        os.remove(file_path)


def delete_uploaded_audio(url):
    if not url or not url.startswith("/static/uploads/messages/"):
        return
    upload_root = os.path.abspath(os.path.join(current_app.root_path, current_app.config["UPLOAD_FOLDER"]))
    file_path = os.path.abspath(os.path.join(current_app.root_path, url.lstrip("/").replace("/", os.sep)))
    if os.path.commonpath((upload_root, file_path)) == upload_root and os.path.isfile(file_path):
        os.remove(file_path)


def delete_unreferenced_message_uploads(image_urls, audio_urls):
    from models import Message

    for url in set(image_urls):
        if url and not Message.query.filter_by(image=url).first():
            delete_uploaded_image(url)
    for url in set(audio_urls):
        if url and not Message.query.filter_by(audio=url).first():
            delete_uploaded_audio(url)
