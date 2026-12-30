"""Windows-only NTFS helpers. Never chmod a shared file, even during cleanup."""
from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as wt
import msvcrt
import os

k = c.WinDLL("kernel32", use_last_error=True)
k.CreateFileW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, c.c_void_p, wt.DWORD, wt.DWORD, wt.HANDLE]
k.CreateFileW.restype = wt.HANDLE
k.CloseHandle.argtypes = [wt.HANDLE]
k.GetVolumeInformationByHandleW.argtypes = [
    wt.HANDLE, wt.LPWSTR, wt.DWORD, c.c_void_p, c.c_void_p, c.c_void_p, wt.LPWSTR, wt.DWORD]
for fn in (k.GetFileInformationByHandleEx, k.SetFileInformationByHandle):
    fn.argtypes = [wt.HANDLE, c.c_int, c.c_void_p, wt.DWORD]

GENERIC_READ = 0x80000000
DELETE = 0x10000
SHARE_READ_DELETE = 1 | 4
OPEN_EXISTING = 3
OPEN_REPARSE_POINT = 0x00200000
FILE_STANDARD_INFO = 1
FILE_STREAM_INFO = 7
FILE_DISPOSITION_INFO_EX = 21
FILE_RENAME_INFO_EX = 22


class StandardInfo(c.Structure):
    _fields_ = [("allocation", c.c_longlong), ("size", c.c_longlong), ("links", wt.DWORD),
                ("pending", c.c_ubyte), ("directory", c.c_ubyte)]


class RenameInfo(c.Structure):
    _fields_ = [("flags", wt.DWORD), ("root", wt.HANDLE), ("length", wt.DWORD),
                ("name", c.c_wchar * 1)]


def check(ok):
    if not ok:
        raise c.WinError(c.get_last_error())


def handle_for(path, access):
    handle = k.CreateFileW(str(path), access, SHARE_READ_DELETE, None, OPEN_EXISTING,
                           OPEN_REPARSE_POINT, None)
    if handle == wt.HANDLE(-1).value:
        raise c.WinError(c.get_last_error())
    return handle


@contextmanager
def locked_read(path):
    """Deny concurrent writers through hashing, swap and rollback."""
    handle = handle_for(path, GENERIC_READ)
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except BaseException:
        k.CloseHandle(handle)
        raise
    with os.fdopen(fd, "rb") as stream:
        yield stream


def allocation(stream):
    """Return allocated bytes only on NTFS and with one unnamed data stream."""
    handle = msvcrt.get_osfhandle(stream.fileno())
    fs = c.create_unicode_buffer(40)
    check(k.GetVolumeInformationByHandleW(handle, None, 0, None, None, None, fs, len(fs)))
    if fs.value != "NTFS":
        return None
    streams = c.create_string_buffer(4096)
    check(k.GetFileInformationByHandleEx(handle, FILE_STREAM_INFO, streams, c.sizeof(streams)))
    # FILE_STREAM_INFO starts with two DWORDs, two LARGE_INTEGERs, then UTF-16.
    if wt.DWORD.from_buffer(streams).value or c.wstring_at(c.addressof(streams) + 24, 7) != "::$DATA":
        return None
    info = StandardInfo()
    check(k.GetFileInformationByHandleEx(handle, FILE_STANDARD_INFO, c.byref(info), c.sizeof(info)))
    return None if info.directory or info.pending else info.allocation


def replace(stage, dest):
    """Single NTFS rename. The destination is never removed before its replacement."""
    name = str(dest).encode("utf-16-le")
    buffer = c.create_string_buffer(c.sizeof(RenameInfo) + len(name))
    info = RenameInfo.from_buffer(buffer)
    # REPLACE_IF_EXISTS | POSIX_SEMANTICS | IGNORE_READONLY_ATTRIBUTE
    info.flags = 0x01 | 0x02 | 0x40
    info.length = len(name)
    c.memmove(c.addressof(buffer) + RenameInfo.name.offset, name, len(name))
    handle = handle_for(stage, DELETE)
    try:
        check(k.SetFileInformationByHandle(handle, FILE_RENAME_INFO_EX, buffer, len(buffer)))
    finally:
        k.CloseHandle(handle)


def drop_temp(path):
    """Unlink just this name, keeping all attributes on surviving names intact."""
    handle = handle_for(path, DELETE)
    try:
        flags = wt.DWORD(0x01 | 0x02 | 0x10)  # DELETE | POSIX | IGNORE_READONLY_ATTRIBUTE
        check(k.SetFileInformationByHandle(handle, FILE_DISPOSITION_INFO_EX,
                                           c.byref(flags), c.sizeof(flags)))
    finally:
        k.CloseHandle(handle)
