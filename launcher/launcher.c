// HWAoI-Launcher.exe: native Windows entry point for the launcher. No game data is embedded.
//
// Lives in the compiler bundle folder (the one holding HWAoI-Compiler.exe, python\ and source\) and starts
//   python\pythonw.exe -E -s source\launcher\gui.py --bundle <that folder> [arguments]
// with the bundle folder as the working directory. No console window.
// Build (Windows, the bundle's llvm-mingw): clang -O2 -mwindows -municode launcher/launcher.c -o HWAoI-Launcher.exe
// Build (Linux): x86_64-w64-mingw32-gcc -O2 -mwindows -municode launcher/launcher.c -o HWAoI-Launcher.exe
#include <windows.h>
#include <wchar.h>

#define CHARS 32768

static int fail(const wchar_t *what) {
    wchar_t text[1024];
    swprintf(text, 1024,
             L"%ls\n\nHWAoI-Launcher.exe and its source\\launcher folder go inside the extracted HWAoI compiler "
             L"folder, the one that holds HWAoI-Compiler.exe and the python folder. Extract the launcher ZIP there, "
             L"then open HWAoI-Launcher.exe again.", what);
    MessageBoxW(NULL, text, L"HWAoI Launcher", MB_OK | MB_ICONERROR);
    return 1;
}

static int exists(const wchar_t *path) {
    return GetFileAttributesW(path) != INVALID_FILE_ATTRIBUTES;
}

int WINAPI wWinMain(HINSTANCE instance, HINSTANCE previous, PWSTR arguments, int show) {
    (void)instance; (void)previous; (void)show;
    static wchar_t folder[CHARS], python[CHARS], script[CHARS], command[CHARS];
    DWORD n = GetModuleFileNameW(NULL, folder, CHARS);
    if (!n || n >= CHARS) return fail(L"Cannot find where HWAoI-Launcher.exe is.");
    while (n && folder[n - 1] != L'\\') n--;
    if (!n) return fail(L"Cannot find where HWAoI-Launcher.exe is.");
    folder[n - 1] = 0;
    if (swprintf(python, CHARS, L"%ls\\python\\pythonw.exe", folder) < 0 ||
        swprintf(script, CHARS, L"%ls\\source\\launcher\\gui.py", folder) < 0)
        return fail(L"The folder path is too long.");
    if (!exists(python)) return fail(L"The compiler's python folder is missing next to HWAoI-Launcher.exe.");
    if (!exists(script)) return fail(L"source\\launcher\\gui.py is missing next to HWAoI-Launcher.exe.");
    if (swprintf(command, CHARS, L"\"%ls\" -E -s \"%ls\" --bundle \"%ls\" %ls", python, script, folder,
                 arguments ? arguments : L"") < 0)
        return fail(L"The folder path is too long.");
    STARTUPINFOW startup = {.cb = sizeof startup};
    PROCESS_INFORMATION process;
    if (!CreateProcessW(python, command, NULL, NULL, FALSE, 0, NULL, folder, &startup, &process))
        return fail(L"Windows could not start the launcher's Python.");
    CloseHandle(process.hThread);
    CloseHandle(process.hProcess);
    return 0;
}
