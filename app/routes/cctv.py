"""CCTV inventory and configuration routes (no video delivery endpoints)."""

import uuid

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from app.cctv_security import encrypt_cctv_secret
from auth_helpers import audit, get_current_user, require_role
from database import execute, query_all, query_one

cctv_bp = Blueprint("cctv", __name__, url_prefix="/cctv")
ALLOWED_DEVICE_TYPES = {"NVR", "DVR"}


def _user():
    return get_current_user()


def _clean(value, limit=255):
    value = (value or "").strip()
    return value[:limit] or None


def _cctv_audit(action, record_id=None, summary=None):
    # Audit summaries contain metadata only; credentials and connection URLs are never recorded.
    audit(action, "CCTV", record_id=record_id, new=summary)


@cctv_bp.route("")
@cctv_bp.route("/")
@require_role("MANAGER", "OWNER")
def dashboard():
    stats = {
        "cameras": query_one("SELECT COUNT(*) AS total FROM cctv_camera")["total"],
        "groups": query_one("SELECT COUNT(*) AS total FROM cctv_camera_group")["total"],
        "devices": query_one("SELECT COUNT(*) AS total FROM cctv_recorder")["total"],
    }
    floors = query_all("""
        SELECT floor, COUNT(*) AS camera_count
        FROM cctv_camera
        GROUP BY floor ORDER BY floor
    """)
    recent = query_all("""
        SELECT al.action, al.record_id, al.created_at, u.full_name
        FROM audit_log al LEFT JOIN `user` u ON u.id=al.user_id
        WHERE al.module='CCTV' ORDER BY al.created_at DESC LIMIT 8
    """)
    return render_template("cctv/dashboard.html", user=_user(), stats=stats, floors=floors, recent=recent)


@cctv_bp.route("/cameras")
@require_role("MANAGER", "OWNER")
def cameras():
    rows = query_all("""
        SELECT c.id, c.name, c.floor, c.location, c.manufacturer, c.model,
               c.channel_number, g.name AS group_name, r.name AS recorder_name
        FROM cctv_camera c
        LEFT JOIN cctv_camera_group g ON g.id=c.group_id
        LEFT JOIN cctv_recorder r ON r.id=c.recorder_id
        ORDER BY c.floor, c.name
    """)
    return render_template("cctv/cameras.html", user=_user(), rows=rows)


@cctv_bp.route("/cameras/add", methods=["GET", "POST"])
@require_role("MANAGER", "OWNER")
def camera_add():
    if request.method == "POST":
        name = _clean(request.form.get("name"))
        floor = _clean(request.form.get("floor"), 50)
        if not name or not floor:
            flash("Camera name and floor are required.", "danger")
            return redirect(url_for("cctv.camera_add"))
        group_id = _clean(request.form.get("group_id"), 36)
        recorder_id = _clean(request.form.get("recorder_id"), 36)
        if group_id and not query_one("SELECT id FROM cctv_camera_group WHERE id=%s", (group_id,)):
            flash("Choose a valid camera group.", "danger")
            return redirect(url_for("cctv.camera_add"))
        if recorder_id and not query_one("SELECT id FROM cctv_recorder WHERE id=%s", (recorder_id,)):
            flash("Choose a valid NVR/DVR device.", "danger")
            return redirect(url_for("cctv.camera_add"))
        try:
            secrets = (
                encrypt_cctv_secret(_clean(request.form.get("connection_url"), 2048)),
                encrypt_cctv_secret(_clean(request.form.get("connection_username"), 255)),
                encrypt_cctv_secret(_clean(request.form.get("connection_password"), 1024)),
            )
        except RuntimeError as exc:
            flash(str(exc), "danger")
            return redirect(url_for("cctv.camera_add"))
        camera_id = str(uuid.uuid4())
        execute("""
            INSERT INTO cctv_camera
              (id,name,floor,location,group_id,recorder_id,channel_number,manufacturer,model,
               connection_url_ciphertext,connection_username_ciphertext,connection_password_ciphertext,notes)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """, (camera_id, name, floor, _clean(request.form.get("location")), group_id, recorder_id,
              _clean(request.form.get("channel_number"), 20), _clean(request.form.get("manufacturer")),
              _clean(request.form.get("model")), *secrets, _clean(request.form.get("notes"), 2000)), commit=True)
        _cctv_audit("CAMERA_REGISTERED", camera_id, f"Camera registered: {name} ({floor})")
        flash("Camera registered. Status is NOT CONFIGURED until actual hardware is connected.", "success")
        return redirect(url_for("cctv.cameras"))
    return render_template("cctv/camera_form.html", user=_user(), camera=None,
                           groups=query_all("SELECT id,name,floor FROM cctv_camera_group ORDER BY floor,name"),
                           recorders=query_all("SELECT id,name,device_type FROM cctv_recorder ORDER BY name"))


@cctv_bp.route("/cameras/<camera_id>/edit", methods=["GET", "POST"])
@require_role("MANAGER", "OWNER")
def camera_edit(camera_id):
    camera = query_one("""
        SELECT id,name,floor,location,group_id,recorder_id,channel_number,manufacturer,model,notes
        FROM cctv_camera WHERE id=%s
    """, (camera_id,))
    if not camera:
        abort(404)
    if request.method == "POST":
        name = _clean(request.form.get("name"))
        floor = _clean(request.form.get("floor"), 50)
        if not name or not floor:
            flash("Camera name and floor are required.", "danger")
            return redirect(url_for("cctv.camera_edit", camera_id=camera_id))
        group_id = _clean(request.form.get("group_id"), 36)
        recorder_id = _clean(request.form.get("recorder_id"), 36)
        if group_id and not query_one("SELECT id FROM cctv_camera_group WHERE id=%s", (group_id,)):
            flash("Choose a valid camera group.", "danger")
            return redirect(url_for("cctv.camera_edit", camera_id=camera_id))
        if recorder_id and not query_one("SELECT id FROM cctv_recorder WHERE id=%s", (recorder_id,)):
            flash("Choose a valid NVR/DVR device.", "danger")
            return redirect(url_for("cctv.camera_edit", camera_id=camera_id))
        try:
            new_url = encrypt_cctv_secret(_clean(request.form.get("connection_url"), 2048))
            new_username = encrypt_cctv_secret(_clean(request.form.get("connection_username"), 255))
            new_password = encrypt_cctv_secret(_clean(request.form.get("connection_password"), 1024))
        except RuntimeError as exc:
            flash(str(exc), "danger")
            return redirect(url_for("cctv.camera_edit", camera_id=camera_id))
        execute("""
            UPDATE cctv_camera SET name=%s,floor=%s,location=%s,group_id=%s,recorder_id=%s,
              channel_number=%s,manufacturer=%s,model=%s,
              connection_url_ciphertext=COALESCE(%s,connection_url_ciphertext),
              connection_username_ciphertext=COALESCE(%s,connection_username_ciphertext),
              connection_password_ciphertext=COALESCE(%s,connection_password_ciphertext),notes=%s
            WHERE id=%s
        """, (name, floor, _clean(request.form.get("location")), group_id, recorder_id,
              _clean(request.form.get("channel_number"), 20), _clean(request.form.get("manufacturer")),
              _clean(request.form.get("model")), new_url, new_username, new_password,
              _clean(request.form.get("notes"), 2000), camera_id), commit=True)
        _cctv_audit("CAMERA_UPDATED", camera_id, f"Camera updated: {name} ({floor})")
        flash("Camera details updated. Status remains NOT CONFIGURED.", "success")
        return redirect(url_for("cctv.cameras"))
    return render_template("cctv/camera_form.html", user=_user(), camera=camera,
                           groups=query_all("SELECT id,name,floor FROM cctv_camera_group ORDER BY floor,name"),
                           recorders=query_all("SELECT id,name,device_type FROM cctv_recorder ORDER BY name"))


@cctv_bp.route("/groups")
@require_role("MANAGER", "OWNER")
def groups():
    rows = query_all("""
        SELECT g.id,g.name,g.floor,g.description,COUNT(c.id) AS camera_count
        FROM cctv_camera_group g LEFT JOIN cctv_camera c ON c.group_id=g.id
        GROUP BY g.id,g.name,g.floor,g.description ORDER BY g.floor,g.name
    """)
    return render_template("cctv/groups.html", user=_user(), rows=rows)


@cctv_bp.route("/groups/add", methods=["GET", "POST"])
@require_role("MANAGER", "OWNER")
def group_add():
    if request.method == "POST":
        name, floor = _clean(request.form.get("name")), _clean(request.form.get("floor"), 50)
        if not name or not floor:
            flash("Group name and floor are required.", "danger")
            return redirect(url_for("cctv.group_add"))
        group_id = str(uuid.uuid4())
        execute("INSERT INTO cctv_camera_group (id,name,floor,description) VALUES (%s,%s,%s,%s)",
                (group_id, name, floor, _clean(request.form.get("description"), 2000)), commit=True)
        _cctv_audit("CAMERA_GROUP_CREATED", group_id, f"Group created: {name} ({floor})")
        flash("Camera group created.", "success")
        return redirect(url_for("cctv.groups"))
    return render_template("cctv/group_form.html", user=_user(), group=None)


@cctv_bp.route("/groups/<group_id>/edit", methods=["GET", "POST"])
@require_role("MANAGER", "OWNER")
def group_edit(group_id):
    group = query_one("SELECT id,name,floor,description FROM cctv_camera_group WHERE id=%s", (group_id,))
    if not group:
        abort(404)
    if request.method == "POST":
        name, floor = _clean(request.form.get("name")), _clean(request.form.get("floor"), 50)
        if not name or not floor:
            flash("Group name and floor are required.", "danger")
            return redirect(url_for("cctv.group_edit", group_id=group_id))
        execute("UPDATE cctv_camera_group SET name=%s,floor=%s,description=%s WHERE id=%s",
                (name, floor, _clean(request.form.get("description"), 2000), group_id), commit=True)
        _cctv_audit("CAMERA_GROUP_UPDATED", group_id, f"Group updated: {name} ({floor})")
        flash("Camera group updated.", "success")
        return redirect(url_for("cctv.groups"))
    return render_template("cctv/group_form.html", user=_user(), group=group)


@cctv_bp.route("/devices")
@require_role("MANAGER", "OWNER")
def devices():
    rows = query_all("""
        SELECT r.id,r.name,r.device_type,r.manufacturer,r.model,r.serial_number,
               r.floor,r.channel_count,COUNT(c.id) AS camera_count
        FROM cctv_recorder r LEFT JOIN cctv_camera c ON c.recorder_id=r.id
        GROUP BY r.id,r.name,r.device_type,r.manufacturer,r.model,r.serial_number,
                 r.floor,r.channel_count ORDER BY r.floor,r.name
    """)
    return render_template("cctv/devices.html", user=_user(), rows=rows)


@cctv_bp.route("/devices/add", methods=["GET", "POST"])
@require_role("MANAGER", "OWNER")
def device_add():
    if request.method == "POST":
        name = _clean(request.form.get("name"))
        device_type = request.form.get("device_type")
        floor = _clean(request.form.get("floor"), 50)
        if not name or not floor or device_type not in ALLOWED_DEVICE_TYPES:
            flash("Name, device type, and floor are required.", "danger")
            return redirect(url_for("cctv.device_add"))
        try:
            secrets = (
                encrypt_cctv_secret(_clean(request.form.get("management_address"), 2048)),
                encrypt_cctv_secret(_clean(request.form.get("connection_username"), 255)),
                encrypt_cctv_secret(_clean(request.form.get("connection_password"), 1024)),
            )
        except RuntimeError as exc:
            flash(str(exc), "danger")
            return redirect(url_for("cctv.device_add"))
        channel_count = request.form.get("channel_count", type=int)
        if channel_count is not None and not 1 <= channel_count <= 256:
            flash("Channel count must be between 1 and 256.", "danger")
            return redirect(url_for("cctv.device_add"))
        device_id = str(uuid.uuid4())
        execute("""
            INSERT INTO cctv_recorder
              (id,name,device_type,manufacturer,model,serial_number,floor,channel_count,
               management_address_ciphertext,connection_username_ciphertext,connection_password_ciphertext,notes)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """, (device_id, name, device_type, _clean(request.form.get("manufacturer")),
              _clean(request.form.get("model")), _clean(request.form.get("serial_number")), floor,
              channel_count, *secrets, _clean(request.form.get("notes"), 2000)), commit=True)
        _cctv_audit("RECORDER_REGISTERED", device_id, f"{device_type} registered: {name} ({floor})")
        flash("NVR/DVR registered. Status is NOT CONFIGURED until hardware is connected.", "success")
        return redirect(url_for("cctv.devices"))
    return render_template("cctv/device_form.html", user=_user(), device=None)


@cctv_bp.route("/devices/<device_id>/edit", methods=["GET", "POST"])
@require_role("MANAGER", "OWNER")
def device_edit(device_id):
    device = query_one("""
        SELECT id,name,device_type,manufacturer,model,serial_number,floor,channel_count,notes
        FROM cctv_recorder WHERE id=%s
    """, (device_id,))
    if not device:
        abort(404)
    if request.method == "POST":
        name, device_type, floor = _clean(request.form.get("name")), request.form.get("device_type"), _clean(request.form.get("floor"), 50)
        if not name or not floor or device_type not in ALLOWED_DEVICE_TYPES:
            flash("Name, device type, and floor are required.", "danger")
            return redirect(url_for("cctv.device_edit", device_id=device_id))
        channel_count = request.form.get("channel_count", type=int)
        if channel_count is not None and not 1 <= channel_count <= 256:
            flash("Channel count must be between 1 and 256.", "danger")
            return redirect(url_for("cctv.device_edit", device_id=device_id))
        try:
            new_address = encrypt_cctv_secret(_clean(request.form.get("management_address"), 2048))
            new_username = encrypt_cctv_secret(_clean(request.form.get("connection_username"), 255))
            new_password = encrypt_cctv_secret(_clean(request.form.get("connection_password"), 1024))
        except RuntimeError as exc:
            flash(str(exc), "danger")
            return redirect(url_for("cctv.device_edit", device_id=device_id))
        execute("""
            UPDATE cctv_recorder SET name=%s,device_type=%s,manufacturer=%s,model=%s,serial_number=%s,
              floor=%s,channel_count=%s,
              management_address_ciphertext=COALESCE(%s,management_address_ciphertext),
              connection_username_ciphertext=COALESCE(%s,connection_username_ciphertext),
              connection_password_ciphertext=COALESCE(%s,connection_password_ciphertext),notes=%s
            WHERE id=%s
        """, (name, device_type, _clean(request.form.get("manufacturer")), _clean(request.form.get("model")),
              _clean(request.form.get("serial_number")), floor, channel_count, new_address,
              new_username, new_password, _clean(request.form.get("notes"), 2000), device_id), commit=True)
        _cctv_audit("RECORDER_UPDATED", device_id, f"{device_type} updated: {name} ({floor})")
        flash("NVR/DVR details updated. Status remains NOT CONFIGURED.", "success")
        return redirect(url_for("cctv.devices"))
    return render_template("cctv/device_form.html", user=_user(), device=device)


@cctv_bp.route("/audit-logs")
@require_role("MANAGER", "OWNER")
def audit_logs():
    rows = query_all("""
        SELECT al.action,al.record_id,al.previous_value,al.new_value,al.ip_address,al.created_at,
               al.user_role,u.full_name
        FROM audit_log al LEFT JOIN `user` u ON u.id=al.user_id
        WHERE al.module='CCTV' ORDER BY al.created_at DESC LIMIT 250
    """)
    return render_template("cctv/audit.html", user=_user(), rows=rows)
