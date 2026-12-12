"""OS-specific worker resource controls, separate from PDF algorithms.

Not a security sandbox. Guard installation failure must terminate the worker
before it reads any source bytes. The parent also enforces a wall timeout.
"""
import sys

SUPPORTED_PLATFORMS=("linux","darwin","win32")
_JOB_HANDLE=None


def supported_platform():
    return sys.platform in SUPPORTED_PLATFORMS


def _posix(memory,cpu,output):
    import resource
    limits=((resource.RLIMIT_AS,memory),(resource.RLIMIT_CPU,cpu),
            (resource.RLIMIT_FSIZE,output),(resource.RLIMIT_CORE,0))
    for kind,value in limits:
        resource.setrlimit(kind,(value,value))
        if resource.getrlimit(kind)!=(value,value):
            raise RuntimeError("Worker resource limit not installed")


def _windows(memory,cpu):
    import ctypes as c
    from ctypes import wintypes as w

    class Basic(c.Structure):
        _fields_=[("PerProcessUserTimeLimit",c.c_longlong),("PerJobUserTimeLimit",c.c_longlong),
                  ("LimitFlags",w.DWORD),("MinimumWorkingSetSize",c.c_size_t),
                  ("MaximumWorkingSetSize",c.c_size_t),("ActiveProcessLimit",w.DWORD),
                  ("Affinity",c.c_size_t),("PriorityClass",w.DWORD),("SchedulingClass",w.DWORD)]

    class IO(c.Structure):
        _fields_=[(name,c.c_ulonglong) for name in (
            "ReadOperationCount","WriteOperationCount","OtherOperationCount",
            "ReadTransferCount","WriteTransferCount","OtherTransferCount")]

    class Extended(c.Structure):
        _fields_=[("BasicLimitInformation",Basic),("IoInfo",IO),
                  ("ProcessMemoryLimit",c.c_size_t),("JobMemoryLimit",c.c_size_t),
                  ("PeakProcessMemoryUsed",c.c_size_t),("PeakJobMemoryUsed",c.c_size_t)]

    k=c.WinDLL("kernel32",use_last_error=True)
    k.CreateJobObjectW.argtypes=[c.c_void_p,w.LPCWSTR]
    k.CreateJobObjectW.restype=w.HANDLE
    k.SetInformationJobObject.argtypes=[w.HANDLE,c.c_int,c.c_void_p,w.DWORD]
    k.SetInformationJobObject.restype=w.BOOL
    k.QueryInformationJobObject.argtypes=[w.HANDLE,c.c_int,c.c_void_p,w.DWORD,c.POINTER(w.DWORD)]
    k.QueryInformationJobObject.restype=w.BOOL
    k.GetCurrentProcess.argtypes=[]
    k.GetCurrentProcess.restype=w.HANDLE
    k.AssignProcessToJobObject.argtypes=[w.HANDLE,w.HANDLE]
    k.AssignProcessToJobObject.restype=w.BOOL
    k.CloseHandle.argtypes=[w.HANDLE]
    k.CloseHandle.restype=w.BOOL
    job=k.CreateJobObjectW(None,None)
    if not job:
        raise c.WinError(c.get_last_error())
    config=Extended()
    # JOB_OBJECT_LIMIT_PROCESS_TIME | PROCESS_MEMORY | KILL_ON_JOB_CLOSE
    flags=0x00000002|0x00000100|0x00002000
    config.BasicLimitInformation.LimitFlags=flags
    config.BasicLimitInformation.PerProcessUserTimeLimit=cpu*10_000_000
    config.ProcessMemoryLimit=memory
    assigned=False
    try:
        if not k.SetInformationJobObject(job,9,c.byref(config),c.sizeof(config)):
            raise c.WinError(c.get_last_error())
        check=Extended()
        if not k.QueryInformationJobObject(job,9,c.byref(check),c.sizeof(check),None):
            raise c.WinError(c.get_last_error())
        if ((check.BasicLimitInformation.LimitFlags & flags)!=flags or
            check.BasicLimitInformation.PerProcessUserTimeLimit!=cpu*10_000_000 or
            check.ProcessMemoryLimit!=memory):
            raise RuntimeError("Job resource limit not installed")
        if not k.AssignProcessToJobObject(job,k.GetCurrentProcess()):
            raise c.WinError(c.get_last_error())
        assigned=True
        # Own the handle for the lifetime of the worker. Closing it early
        # would terminate this process because KILL_ON_JOB_CLOSE is enabled.
        global _JOB_HANDLE
        _JOB_HANDLE=job
    finally:
        if not assigned:
            k.CloseHandle(job)


def install_limits(memory,cpu,output):
    if any(type(v) is not int or v<=0 for v in (memory,cpu,output)):
        raise ValueError("Invalid worker limits")
    if sys.platform in ("linux","darwin"):
        _posix(memory,cpu,output)
    elif sys.platform=="win32":
        _windows(memory,cpu)
    else:
        raise RuntimeError("Unsupported worker platform")


def write_record(record_json,max_output):
    """Byte-bound UTF-8 output, independent of console encoding/newline mode."""
    data=record_json.encode("utf-8",errors="strict")
    if len(data)>max_output:
        raise ValueError("Worker output limit")
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()
