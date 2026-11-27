#!/usr/bin/python

"""
失败的。
"""

import os
import ctypes
import ctypes.util

def auto_mount_syscall(device: str, mount_point: str):
    # 1. 确保挂载点目录存在
    if not os.path.exists(mount_point):
        try:
            os.makedirs(mount_point, exist_ok=True)
        except PermissionError:
            raise PermissionError(f"权限不足，无法创建目录 {mount_point}")

    # 2. 加载 Linux 的 C 标准库 (glibc)
    # 使用 ctypes.util.find_library 自动寻找 libc 的路径，比硬编码 "libc.so.6" 更健壮
    libc_path = ctypes.util.find_library("c")
    if not libc_path:
        raise RuntimeError("无法定位系统的 C 标准库 (libc)")
    libc = ctypes.CDLL(libc_path, use_errno=True)

    # 3. 定义 mount 系统调用的函数签名
    # int mount(const char *source, const char *target, const char *filesystemtype, unsigned long mountflags, const void *data);
    libc.mount.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_ulong, ctypes.c_void_p]
    libc.mount.restype = ctypes.c_int

    # 4. 准备参数
    # C语言需要字节串(bytes)，所以要把 Python 的 str 编码为 utf-8
    source = device.encode('utf-8')
    target = mount_point.encode('utf-8')
    
    # 核心：文件系统类型传 None (即 C 中的 NULL)，让内核自动探测
    fstype = None 
    
    mountflags = 0  # 0 表示默认读写挂载，可传入 MS_RDONLY 等标志位
    data = None     # 额外的文件系统特定数据，通常不需要

    # 5. 执行系统调用
    ret = libc.mount(source, target, fstype, mountflags, data)

    # 6. 检查返回值并处理错误
    if ret != 0:
        # 获取底层 C 库设置的 errno
        error_code = ctypes.get_errno()
        error_msg = os.strerror(error_code)
        raise OSError(error_code, f"挂载失败: {error_msg}")
        
    print(f"成功将 {device} 挂载到 {mount_point}")

# 使用示例 (需要 root 权限运行)
if __name__ == "__main__":
    import sys
    device = sys.argv[1]
    target = sys.argv[2]
    try:
        # 假设设备为 /dev/sdb1，挂载到 /mnt/mydisk
        #auto_mount_syscall("/dev/sdb1", "/mnt/mydisk")
        auto_mount_syscall(device, target)
    except Exception as e:
        #print(e)
        raise e
