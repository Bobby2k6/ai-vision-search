"""
"My Videos" routes: list, upload, retry and delete footage added from this computer.
"""
from flask import Blueprint, current_app, jsonify, request

from backend.manual_uploads import UploadError

manual_bp = Blueprint("manual_api", __name__)


def get_manual_uploads():
    manager = current_app.config.get("MANUAL_UPLOADS")
    if manager is None:
        raise UploadError("My Videos is not available.")
    return manager


@manual_bp.errorhandler(UploadError)
def upload_error(err):
    return jsonify({"error": str(err)}), 400


@manual_bp.route("/api/manual-videos")
def list_videos():
    return jsonify({"videos": get_manual_uploads().list()})


@manual_bp.route("/api/manual-videos", methods=["POST"])
def add_video():
    """The request body is the video itself (not a form), so a large file is written to the disk only once."""
    name = get_manual_uploads().save(request.args.get("name", ""), request.stream, request.content_length or 0)
    return jsonify({"ok": True, "name": name})


def _name():
    return str((request.get_json(silent=True) or {}).get("name", ""))


@manual_bp.route("/api/manual-videos/retry", methods=["POST"])
def retry_video():
    get_manual_uploads().retry(_name())
    return jsonify({"ok": True})


@manual_bp.route("/api/manual-videos/delete", methods=["POST"])
def delete_video():
    get_manual_uploads().delete(_name())
    return jsonify({"ok": True})
