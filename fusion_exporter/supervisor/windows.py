"""What the supervisor needs from Windows: Fusion's process, keeping the machine
awake, and the screen-saver lock (SPEC.md sections 10 and 12).

Three things here are unverified against a current Fusion install and recorded in
SPEC.md section 14.10: where the launcher lives, the process names, and whether
killing the process leaves a recovery prompt on the next start.
"""

import ctypes
import glob
import os
import subprocess
import tempfile

#: Killed by image name. Fusion is started through its launcher, which hands over
#: to the main process, so the supervisor never holds the real process id.
PROCESS_NAMES = ('Fusion360.exe', 'FusionLauncher.exe')

#: Whether Fusion is alive is judged by the main process alone. The launcher was
#: observed to stay running beside it, and would outlive a crashed Fusion -- a
#: crash would then only be noticed by the stall watchdog, minutes later.
MAIN_PROCESS = 'Fusion360.exe'

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002


def launcher_base():
    return os.path.join(os.environ.get('LOCALAPPDATA', ''), 'Autodesk', 'webdeploy',
                        'production')


def find_launcher(base=None):
    """The FusionLauncher.exe that Fusion's own shortcut starts, or None.

    That is the one with its FusionLauncher.exe.ini beside it, which names the
    current Fusion360.exe; the newest such, should there be several. An update
    can leave a newer FusionLauncher.exe in the version folder itself, without
    the .ini: started, it only shows "Configuration file ... is missing or
    incomplete" (observed 2026-12-06), so the newest launcher is not the right one.
    """
    base = launcher_base() if base is None else base
    candidates = [path for path in glob.glob(os.path.join(base, '*', 'FusionLauncher.exe'))
                  if os.path.isfile(path + '.ini')]
    if not candidates:
        return None
    return max(candidates, key=lambda path: os.path.getmtime(path + '.ini'))


def running_image_names():
    try:
        output = subprocess.run(['tasklist', '/FO', 'CSV', '/NH'],
                                capture_output=True, text=True, check=False).stdout
    except OSError:
        return set()
    names = set()
    for line in output.splitlines():
        if line.startswith('"'):
            names.add(line.split('","', 1)[0].strip('"').lower())
    return names


def fusion_running(process_names=PROCESS_NAMES):
    running = running_image_names()
    return any(name.lower() in running for name in process_names)


class FusionProcess:
    """Launches and kills Fusion. Assumes no other Fusion is running -- the
    supervisor refuses to start if one is (SPEC.md section 12)."""

    def __init__(self, executable, process_names=PROCESS_NAMES,
                 main_process=MAIN_PROCESS):
        self.executable = executable
        self.process_names = process_names
        self.main_process = main_process

    def launch(self):
        subprocess.Popen([self.executable], close_fds=True)

    def is_running(self):
        return fusion_running((self.main_process,))

    def kill(self):
        for name in self.process_names:
            subprocess.run(['taskkill', '/IM', name, '/F', '/T'],
                           capture_output=True, check=False)


class KeepAwake:
    """Holds the system and display awake for the duration (SPEC.md 10.4).

    Prevents sleep, blanking and the screen saver's lock. It cannot prevent a
    person locking the session by hand, which remains a freeze hazard.
    """

    def __enter__(self):
        self._set(ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED)
        return self

    def __exit__(self, *exc):
        self._set(ES_CONTINUOUS)
        return False

    @staticmethod
    def _set(flags):
        try:
            ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint(flags))
        except Exception:
            pass


def screen_lock_minutes():
    """Minutes until a screen saver locks the session, or None if none does."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Control Panel\Desktop') as key:
            def read(name):
                try:
                    return str(winreg.QueryValueEx(key, name)[0])
                except OSError:
                    return ''
            if read('ScreenSaveActive') == '1' and read('ScreenSaverIsSecure') == '1':
                return int(read('ScreenSaveTimeOut') or 0) // 60
    except Exception:
        pass
    return None


def target_writable(path):
    """Whether the Export Target could be written, without creating it.

    Tests the target if it exists, otherwise its nearest existing ancestor -- the
    run creates the rest. Creating the target here would turn a mistyped path in
    the configuration into a real folder just by checking it.
    """
    probe = os.path.abspath(path)
    while not os.path.exists(probe):
        parent = os.path.dirname(probe)
        if parent == probe:
            return False
        probe = parent
    if not os.path.isdir(probe):
        return False
    try:
        with tempfile.NamedTemporaryFile(dir=probe, prefix='.write-check-'):
            pass
        return True
    except OSError:
        return False
