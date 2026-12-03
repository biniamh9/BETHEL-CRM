"""Create signed Apple Wallet membership passes entirely in memory."""

import base64
import hashlib
import json
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

from django.conf import settings
from django.urls import reverse
from PIL import Image, ImageOps


class WalletConfigurationError(RuntimeError):
    pass


def wallet_is_configured():
    required = (
        "APPLE_WALLET_PASS_TYPE_ID", "APPLE_WALLET_TEAM_ID", "APPLE_WALLET_CERTIFICATE_BASE64",
        "APPLE_WALLET_PRIVATE_KEY_BASE64", "APPLE_WALLET_WWDR_CERTIFICATE_BASE64",
    )
    return all(getattr(settings, key, "") for key in required)


def _secret_bytes(value):
    if "-----BEGIN" in value:
        return value.replace("\\n", "\n").encode()
    try:
        return base64.b64decode(value)
    except ValueError as exc:
        raise WalletConfigurationError("An Apple Wallet signing secret is not valid base64.") from exc


def _png(image, size):
    image = ImageOps.contain(image.convert("RGBA"), size, Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", size, (255, 255, 255, 0))
    canvas.alpha_composite(image, ((size[0] - image.width) // 2, (size[1] - image.height) // 2))
    output = BytesIO()
    canvas.save(output, format="PNG", optimize=True)
    return output.getvalue()


def _assets(member):
    logo_path = settings.BASE_DIR / "static" / "img" / "logo-mark.png"
    with Image.open(logo_path) as source:
        assets = {
            "icon.png": _png(source, (29, 29)),
            "icon@2x.png": _png(source, (58, 58)),
            "logo.png": _png(source, (160, 50)),
            "logo@2x.png": _png(source, (320, 100)),
        }
    if member.photo_blob:
        with Image.open(BytesIO(bytes(member.photo_blob))) as portrait:
            assets["thumbnail.png"] = _png(portrait, (90, 90))
            assets["thumbnail@2x.png"] = _png(portrait, (180, 180))
    return assets


def build_member_pass(request, member):
    if not wallet_is_configured():
        raise WalletConfigurationError("Apple Wallet signing has not been configured.")

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.serialization import pkcs7

    card_url = request.build_absolute_uri(reverse("accounts:member_card", args=[member.pk]))
    pass_data = {
        "formatVersion": 1,
        "passTypeIdentifier": settings.APPLE_WALLET_PASS_TYPE_ID,
        "serialNumber": member.member_number,
        "teamIdentifier": settings.APPLE_WALLET_TEAM_ID,
        "organizationName": "Bethel Eritrean Church",
        "description": "Bethel membership card",
        "logoText": "Bethel Eritrean Church",
        "foregroundColor": "rgb(255, 255, 255)",
        "backgroundColor": "rgb(24, 43, 73)",
        "labelColor": "rgb(235, 194, 91)",
        "generic": {
            "primaryFields": [{"key": "member", "label": "MEMBER", "value": member.display_name}],
            "secondaryFields": [{"key": "number", "label": "MEMBER ID", "value": member.member_number}],
            "auxiliaryFields": ([{
                "key": "since", "label": "MEMBER SINCE", "value": member.member_since.isoformat(),
                "dateStyle": "PKDateStyleMedium",
            }] if member.member_since else []),
            "backFields": [
                {"key": "website", "label": "CHURCH WEBSITE", "value": request.build_absolute_uri("/")},
                {"key": "card", "label": "MEMBER CARD", "value": card_url},
                {"key": "privacy", "label": "PRIVACY", "value": "This card identifies an active church membership record. Contact the church if found."},
            ],
        },
        "barcodes": [{
            "format": "PKBarcodeFormatQR", "message": member.member_number,
            "messageEncoding": "iso-8859-1", "altText": member.member_number,
        }],
    }
    files = {"pass.json": json.dumps(pass_data, separators=(",", ":")).encode(), **_assets(member)}
    manifest = {name: hashlib.sha1(data).hexdigest() for name, data in files.items()}
    manifest_bytes = json.dumps(manifest, separators=(",", ":")).encode()

    certificate = x509.load_pem_x509_certificate(_secret_bytes(settings.APPLE_WALLET_CERTIFICATE_BASE64))
    wwdr = x509.load_pem_x509_certificate(_secret_bytes(settings.APPLE_WALLET_WWDR_CERTIFICATE_BASE64))
    password = settings.APPLE_WALLET_PRIVATE_KEY_PASSWORD.encode() if settings.APPLE_WALLET_PRIVATE_KEY_PASSWORD else None
    private_key = serialization.load_pem_private_key(
        _secret_bytes(settings.APPLE_WALLET_PRIVATE_KEY_BASE64), password=password
    )
    signature = (
        pkcs7.PKCS7SignatureBuilder().set_data(manifest_bytes)
        .add_signer(certificate, private_key, hashes.SHA256()).add_certificate(wwdr)
        .sign(serialization.Encoding.DER, [pkcs7.PKCS7Options.DetachedSignature, pkcs7.PKCS7Options.Binary])
    )
    files.update({"manifest.json": manifest_bytes, "signature": signature})
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return output.getvalue()
