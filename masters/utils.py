import os
import re
from django.core.exceptions import ValidationError
from PIL import Image, UnidentifiedImageError

MAX_DOCUMENTO_BYTES = 15 * 1024 * 1024


def es_pasaporte(valor: str) -> bool:
    return str(valor or "").strip().upper().startswith("P:")


def normalizar_pasaporte(pasaporte_raw: str) -> str:
    limpio = re.sub(r"[^A-Za-z0-9]", "", (pasaporte_raw or "").strip().upper())
    if not limpio:
        return ""
    return f"P:{limpio[:12]}"


def validar_pasaporte(pasaporte_raw: str) -> bool:
    raw = (pasaporte_raw or "").strip()
    if es_pasaporte(raw):
        raw = raw[2:]
    limpio = re.sub(r"[\s\-]", "", raw.upper())
    if not re.match(r"^[A-Z0-9]{6,12}$", limpio):
        return False
    return bool(re.search(r"\d", limpio))


def normalizar_rut(rut_raw: str) -> str:
    limpio = re.sub(r"[^0-9kK]", "", (rut_raw or "").strip().upper())
    if len(limpio) < 2:
        return limpio
    cuerpo, dv = limpio[:-1], limpio[-1]
    return f"{cuerpo}-{dv}"


def formatear_rut(rut_raw: str) -> str:
    if es_pasaporte(rut_raw):
        return f"Pasaporte {str(rut_raw).strip()[2:]}"
    norm = normalizar_rut(rut_raw)
    if "-" not in norm:
        return norm
    cuerpo, dv = norm.split("-", 1)
    if not cuerpo.isdigit():
        return norm
    cuerpo_rev = cuerpo[::-1]
    grupos = [cuerpo_rev[i : i + 3] for i in range(0, len(cuerpo_rev), 3)]
    return f"{'.'.join(grupos)[::-1]}-{dv}"


def extraer_numero_documento(valor: str) -> str:
    if es_pasaporte(valor):
        return str(valor).strip()[2:]
    return formatear_rut(valor)


def validar_rut(rut_raw: str) -> bool:
    norm = normalizar_rut(rut_raw)
    if "-" not in norm:
        return False
    cuerpo, dv = norm.split("-", 1)
    if not cuerpo.isdigit() or not (6 <= len(cuerpo) <= 8):
        return False
    if dv not in "0123456789K":
        return False
    suma = 0
    multiplicador = 2
    for ch in reversed(cuerpo):
        suma += int(ch) * multiplicador
        multiplicador = 2 if multiplicador == 7 else multiplicador + 1
    resto = 11 - (suma % 11)
    dv_esperado = "0" if resto == 11 else ("K" if resto == 10 else str(resto))
    return dv == dv_esperado


def texto_requiere_sec(texto: str) -> bool:
    t = (texto or "").lower()
    if re.search(r"\bgas\b", t):
        return True
    return any(pal in t for pal in ("calefont", "electric", "eléctric"))


def validar_archivo_seguro(
    archivo, *, max_bytes: int = MAX_DOCUMENTO_BYTES, permitir_pdf: bool = False
):
    if not archivo:
        raise ValidationError("Debes adjuntar un archivo.")
    if archivo.size == 0:
        raise ValidationError("El archivo adjunto está vacío (0 bytes).")
    if archivo.size > max_bytes:
        raise ValidationError("El archivo supera el límite máximo permitido de 15 MB.")

    ext = os.path.splitext(getattr(archivo, "name", "") or "")[1].lower()
    extensiones = {".jpg", ".jpeg", ".png"}
    if permitir_pdf:
        extensiones.add(".pdf")
    if ext not in extensiones:
        permitidos = ".jpg, .jpeg, .png o .pdf" if permitir_pdf else ".jpg, .jpeg o .png"
        raise ValidationError(f"Formato inválido. Solo se permiten archivos {permitidos}.")

    archivo.seek(0)
    if ext == ".pdf":
        cabecera = archivo.read(5)
        archivo.seek(0)
        if not cabecera.startswith(b"%PDF-"):
            raise ValidationError("El archivo PDF no tiene una cabecera válida.")
        return archivo

    try:
        with Image.open(archivo) as img:
            img.verify()
            formato = (img.format or "").upper()
        archivo.seek(0)
        if formato not in {"JPEG", "PNG"}:
            raise ValidationError("La imagen debe estar en formato JPG o PNG válido.")
    except (UnidentifiedImageError, OSError, SyntaxError) as exc:
        archivo.seek(0)
        raise ValidationError("El archivo está dañado o no es una imagen válida.") from exc
    return archivo
