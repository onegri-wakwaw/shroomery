"""Penyajian berkas bukti transfer dengan pemeriksaan akses eksplisit.

Berkas bukti transfer **tidak** dilayani langsung dari ``MEDIA_ROOT`` supaya
URL mentah tidak bisa dibaca pelanggan lain. Setiap view memanggil
``payment_proof_file_response`` hanya setelah memastikan pemohon berhak:
pemilik tagihan (portal) atau staf tenant yang sama.
"""

import mimetypes

from django.http import FileResponse, Http404


def payment_proof_file_response(proof):
    """Kirim berkas bukti transfer sebagai unduhan inline.

    View pemanggil wajib sudah memeriksa hak akses lebih dulu.
    """
    try:
        handle = proof.file.open("rb")
    except (FileNotFoundError, OSError) as error:
        raise Http404("Berkas bukti transfer tidak ditemukan.") from error
    extension = proof.file.name.rsplit(".", 1)[-1].lower() if "." in proof.file.name else "bin"
    content_type = mimetypes.guess_type(f"bukti.{extension}")[0] or "application/octet-stream"
    response = FileResponse(handle, content_type=content_type)
    response["Content-Disposition"] = (
        f'inline; filename="bukti-transfer-{proof.pk}.{extension}"'
    )
    return response
