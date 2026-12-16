"""Cross-platform owner-only directory and file permissions.

On POSIX, private folders are mode 0700 and private files are mode 0600.
On Windows, POSIX permission bits are ignored by NTFS, so this module uses
Win32 Security Descriptors (protected DACLs granting full access only to the
current user's SID) via ``ctypes`` with no external dependencies.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    _TOKEN_QUERY = 0x0008
    _TOKEN_USER = 1

    _SE_FILE_OBJECT = 1
    _OWNER_SECURITY_INFORMATION = 0x00000001
    _DACL_SECURITY_INFORMATION = 0x00000004
    _PROTECTED_DACL_SECURITY_INFORMATION = 0x80000000

    _SDDL_REVISION_1 = 1
    _SE_DACL_PROTECTED = 0x1000
    _ACL_SIZE_INFORMATION_CLASS = 2
    _ACCESS_ALLOWED_ACE_TYPE = 0

    # Access mask bits that allow modifying, creating, deleting, or changing permissions.
    _WRITE_ACCESS_MASK = (
        0x00000002  # FILE_WRITE_DATA / FILE_ADD_FILE
        | 0x00000004  # FILE_APPEND_DATA / FILE_ADD_SUBDIRECTORY
        | 0x00000010  # FILE_WRITE_EA
        | 0x00000040  # FILE_DELETE_CHILD
        | 0x00000100  # FILE_WRITE_ATTRIBUTES
        | 0x00010000  # DELETE
        | 0x00040000  # WRITE_DAC
        | 0x00080000  # WRITE_OWNER
        | 0x10000000  # GENERIC_ALL
        | 0x40000000  # GENERIC_WRITE
    )

    # OS-privileged principals (analogous to root on POSIX) that appear in
    # default inherited ACLs under %USERPROFILE%.
    _PRIVILEGED_SIDS = frozenset(
        {
            "S-1-5-18",  # NT AUTHORITY\SYSTEM
            "S-1-5-32-544",  # BUILTIN\Administrators
        }
    )

    class _ACL_SIZE_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("AceCount", wintypes.DWORD),
            ("AclBytesInUse", wintypes.DWORD),
            ("AclBytesFree", wintypes.DWORD),
        ]

    class _ACE_HEADER(ctypes.Structure):
        _fields_ = [
            ("AceType", ctypes.c_ubyte),
            ("AceFlags", ctypes.c_ubyte),
            ("AceSize", wintypes.WORD),
        ]

    _kernel32.GetCurrentProcess.argtypes = []
    _kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL
    _kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    _kernel32.LocalFree.restype = ctypes.c_void_p

    _advapi32.OpenProcessToken.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    _advapi32.OpenProcessToken.restype = wintypes.BOOL

    _advapi32.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    _advapi32.GetTokenInformation.restype = wintypes.BOOL

    _advapi32.ConvertSidToStringSidW.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    _advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL

    _advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(wintypes.ULONG),
    ]
    _advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL

    _advapi32.GetSecurityDescriptorDacl.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(wintypes.BOOL),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(wintypes.BOOL),
    ]
    _advapi32.GetSecurityDescriptorDacl.restype = wintypes.BOOL

    _advapi32.GetSecurityDescriptorControl.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(wintypes.WORD),
        ctypes.POINTER(wintypes.DWORD),
    ]
    _advapi32.GetSecurityDescriptorControl.restype = wintypes.BOOL

    _advapi32.GetNamedSecurityInfoW.argtypes = [
        wintypes.LPCWSTR,
        ctypes.c_int,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    _advapi32.GetNamedSecurityInfoW.restype = wintypes.DWORD

    _advapi32.SetNamedSecurityInfoW.argtypes = [
        wintypes.LPCWSTR,
        ctypes.c_int,
        wintypes.DWORD,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    _advapi32.SetNamedSecurityInfoW.restype = wintypes.DWORD

    _advapi32.GetAclInformation.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.c_int,
    ]
    _advapi32.GetAclInformation.restype = wintypes.BOOL

    _advapi32.GetAce.argtypes = [
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    _advapi32.GetAce.restype = wintypes.BOOL

    def _sid_to_str(sid_ptr: ctypes.c_void_p | int) -> str:
        str_ptr = ctypes.c_void_p()
        if not _advapi32.ConvertSidToStringSidW(sid_ptr, ctypes.byref(str_ptr)):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return ctypes.wstring_at(str_ptr.value)
        finally:
            _kernel32.LocalFree(str_ptr)

    def current_user_sid() -> str:
        """Return the current process user's SID string (e.g. 'S-1-5-21-...')."""
        token = wintypes.HANDLE()
        if not _advapi32.OpenProcessToken(
            _kernel32.GetCurrentProcess(), _TOKEN_QUERY, ctypes.byref(token)
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            needed = wintypes.DWORD(0)
            _advapi32.GetTokenInformation(token, _TOKEN_USER, None, 0, ctypes.byref(needed))
            if needed.value == 0:
                raise ctypes.WinError(ctypes.get_last_error())
            buf = ctypes.create_string_buffer(needed.value)
            if not _advapi32.GetTokenInformation(
                token, _TOKEN_USER, buf, needed.value, ctypes.byref(needed)
            ):
                raise ctypes.WinError(ctypes.get_last_error())
            # TOKEN_USER begins with SID_AND_ATTRIBUTES { PSID Sid; DWORD Attributes; }.
            sid_ptr = ctypes.c_void_p.from_buffer(buf)
            return _sid_to_str(sid_ptr)
        finally:
            _kernel32.CloseHandle(token)

    def apply_sddl_dacl(path: Path, sddl: str, *, protected: bool = True) -> None:
        """Apply the DACL from an SDDL string to ``path``."""
        sd = ctypes.c_void_p()
        if not _advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            sddl, _SDDL_REVISION_1, ctypes.byref(sd), None
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            present = wintypes.BOOL()
            dacl = ctypes.c_void_p()
            defaulted = wintypes.BOOL()
            if not _advapi32.GetSecurityDescriptorDacl(
                sd, ctypes.byref(present), ctypes.byref(dacl), ctypes.byref(defaulted)
            ):
                raise ctypes.WinError(ctypes.get_last_error())
            sec_info = _DACL_SECURITY_INFORMATION
            if protected:
                sec_info |= _PROTECTED_DACL_SECURITY_INFORMATION
            err = _advapi32.SetNamedSecurityInfoW(
                str(path), _SE_FILE_OBJECT, sec_info, None, None, dacl, None
            )
            if err != 0:
                raise ctypes.WinError(err)
        finally:
            _kernel32.LocalFree(sd)

    def set_private_acl(path: Path) -> None:
        """Restrict ``path`` to a protected DACL granting access only to the current user."""
        sid = current_user_sid()
        flags = "OICI" if path.is_dir() else ""
        apply_sddl_dacl(path, f"D:P(A;{flags};FA;;;{sid})", protected=True)

    def _inspect_windows_acl(path: Path) -> tuple[str, bool, list[tuple[str, int]] | None]:
        """Return (owner_sid, is_protected, allow_aces) for ``path``.

        ``allow_aces`` is ``None`` if the DACL is NULL (which grants Everyone full access).
        Otherwise it is a list of ``(sid_str, access_mask)`` for all ACCESS_ALLOWED ACEs.
        """
        owner_sid = ctypes.c_void_p()
        dacl = ctypes.c_void_p()
        sd = ctypes.c_void_p()
        err = _advapi32.GetNamedSecurityInfoW(
            str(path),
            _SE_FILE_OBJECT,
            _OWNER_SECURITY_INFORMATION | _DACL_SECURITY_INFORMATION,
            ctypes.byref(owner_sid),
            None,
            ctypes.byref(dacl),
            None,
            ctypes.byref(sd),
        )
        if err != 0:
            raise ctypes.WinError(err)
        try:
            owner_str = _sid_to_str(owner_sid)
            control = wintypes.WORD()
            revision = wintypes.DWORD()
            if not _advapi32.GetSecurityDescriptorControl(
                sd, ctypes.byref(control), ctypes.byref(revision)
            ):
                raise ctypes.WinError(ctypes.get_last_error())
            is_protected = bool(control.value & _SE_DACL_PROTECTED)

            if not dacl.value:
                return owner_str, is_protected, None

            acl_info = _ACL_SIZE_INFORMATION()
            if not _advapi32.GetAclInformation(
                dacl,
                ctypes.byref(acl_info),
                ctypes.sizeof(acl_info),
                _ACL_SIZE_INFORMATION_CLASS,
            ):
                raise ctypes.WinError(ctypes.get_last_error())

            allow_aces: list[tuple[str, int]] = []
            for idx in range(acl_info.AceCount):
                ace_ptr = ctypes.c_void_p()
                if not _advapi32.GetAce(dacl, idx, ctypes.byref(ace_ptr)):
                    raise ctypes.WinError(ctypes.get_last_error())
                header = _ACE_HEADER.from_address(ace_ptr.value)
                if header.AceType == _ACCESS_ALLOWED_ACE_TYPE:
                    mask = wintypes.DWORD.from_address(ace_ptr.value + 4).value
                    sid_str = _sid_to_str(ace_ptr.value + 8)
                    allow_aces.append((sid_str, mask))
            return owner_str, is_protected, allow_aces
        finally:
            _kernel32.LocalFree(sd)

    def is_owner_only(path: Path) -> bool:
        """Return True if ``path`` is owned by the current user and grants access to no one else."""
        me = current_user_sid()
        owner_str, is_protected, allow_aces = _inspect_windows_acl(path)
        if owner_str != me or not is_protected or allow_aces is None:
            return False
        return bool(allow_aces) and all(sid == me for sid, _mask in allow_aces)


def ensure_private_dir(path: Path) -> None:
    """Create ``path`` (and parents) with owner-only permissions if it does not exist yet.

    An existing directory keeps its current permissions.
    """
    if sys.platform == "win32":
        existed = path.exists()
        path.mkdir(parents=True, exist_ok=True)
        if not existed:
            set_private_acl(path)
        return
    path.mkdir(mode=0o700, parents=True, exist_ok=True)


def restrict_file_to_owner(path: Path) -> None:
    """Restrict ``path`` to the current user on Windows (POSIX uses open() mode 0600)."""
    if sys.platform == "win32":
        set_private_acl(path)


def require_private_dir(path: Path, message: str = "~/.freefall must be private (0700)") -> None:
    """Ensure ``path`` exists and is private to the current user.

    If ``path`` already exists and is owned by the current user, and no
    non-owner principal has write access, tighten it to owner-only. If another
    user owns it or any non-owner principal has write access, raise
    ``PermissionError`` without modifying its permissions.
    """
    if sys.platform == "win32":
        ensure_private_dir(path)
        me = current_user_sid()
        owner_str, is_protected, allow_aces = _inspect_windows_acl(path)
        if owner_str != me or allow_aces is None:
            raise PermissionError(message)
        for sid, mask in allow_aces:
            if sid == me or sid in _PRIVILEGED_SIDS:
                continue
            if mask & _WRITE_ACCESS_MASK:
                raise PermissionError(message)
        if not is_protected or any(sid != me for sid, _mask in allow_aces):
            set_private_acl(path)
        if not is_owner_only(path):
            raise PermissionError(message)
        return

    path.mkdir(mode=0o700, exist_ok=True)
    info = path.stat()
    if info.st_uid == os.getuid() and info.st_mode & 0o077 and not info.st_mode & 0o022:
        # Made earlier under the default umask: others could read it but never
        # write to it, so nothing can have been planted and tightening is safe.
        path.chmod(0o700)
        info = path.stat()
    if info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PermissionError(message)
