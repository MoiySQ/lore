"""Per-user Windows Credential Manager storage for desktop model keys."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import re
import uuid

# Keep the original target names so upgrades can read saved model credentials.
_PREFIX = "StudyMate/model/"
_GENERIC = 1
_LOCAL_MACHINE = 2
_NOT_FOUND = 1168


class _Credential(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD), ("Type", wintypes.DWORD), ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR), ("LastWritten", wintypes.FILETIME),
        ("CredentialBlobSize", wintypes.DWORD), ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
        ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p), ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]


def _api():
    api = ctypes.WinDLL("advapi32", use_last_error=True)
    api.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                              ctypes.POINTER(ctypes.POINTER(_Credential))]
    api.CredReadW.restype = wintypes.BOOL
    api.CredWriteW.argtypes = [ctypes.POINTER(_Credential), wintypes.DWORD]
    api.CredWriteW.restype = wintypes.BOOL
    api.CredFree.argtypes = [ctypes.c_void_p]
    api.CredFree.restype = None
    api.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
    api.CredDeleteW.restype = wintypes.BOOL
    return api


def valid_reference(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(_PREFIX + r"[0-9a-f]{32}", value) is not None


def read(reference: str) -> str:
    if not valid_reference(reference):
        return ""
    api = _api()
    result = ctypes.POINTER(_Credential)()
    if not api.CredReadW(reference, _GENERIC, 0, ctypes.byref(result)):
        code = ctypes.get_last_error()
        if code == _NOT_FOUND:
            return ""
        raise ctypes.WinError(code)
    try:
        value = result.contents
        return ctypes.string_at(value.CredentialBlob, value.CredentialBlobSize).decode("utf-8")
    finally:
        api.CredFree(result)


def delete(reference: str) -> None:
    if valid_reference(reference):
        if not _api().CredDeleteW(reference, _GENERIC, 0) and ctypes.get_last_error() != _NOT_FOUND:
            raise ctypes.WinError(ctypes.get_last_error())


def write(secret: str) -> str:
    data = secret.encode("utf-8")
    if not 0 < len(data) <= 2560:
        raise OSError("密钥长度超出 Windows 凭据管理器限制。")
    reference = _PREFIX + uuid.uuid4().hex
    blob = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    value = _Credential(Type=_GENERIC, TargetName=reference, CredentialBlobSize=len(data),
                        CredentialBlob=blob, Persist=_LOCAL_MACHINE, UserName="Lore")
    if not _api().CredWriteW(ctypes.byref(value), 0):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if read(reference) != secret:
            raise OSError("无法验证已写入的模型密钥。")
    except (OSError, UnicodeError):
        try:
            delete(reference)
        except OSError:
            pass
        raise
    return reference
