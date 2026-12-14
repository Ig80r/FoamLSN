#include <windows.h>
#include <wchar.h>

#define BUFFER 32768

int WINAPI wWinMain(HINSTANCE app, HINSTANCE previous, PWSTR arguments, int show) {
    wchar_t directory[BUFFER];
    wchar_t command[BUFFER];
    DWORD length = GetModuleFileNameW(NULL, directory, BUFFER);
    if (!length || length >= BUFFER) {
        return 1;
    }
    wchar_t *separator = wcsrchr(directory, L'\\');
    if (!separator) {
        return 1;
    }
    *separator = L'\0';
    if (swprintf(command, BUFFER, L"\"%ls\\runtime\\pythonw.exe\" -m foamstudio %ls", directory, arguments) < 0) {
        return 1;
    }
    STARTUPINFOW startup = {0};
    PROCESS_INFORMATION process = {0};
    startup.cb = sizeof(startup);
    if (!CreateProcessW(NULL, command, NULL, NULL, FALSE, 0, NULL, directory, &startup, &process)) {
        MessageBoxW(NULL, L"Extraia o pacote completo antes de abrir o FoamStudio.", L"FoamStudio", MB_ICONERROR);
        return 1;
    }
    CloseHandle(process.hThread);
    WaitForSingleObject(process.hProcess, INFINITE);
    DWORD code = 1;
    GetExitCodeProcess(process.hProcess, &code);
    CloseHandle(process.hProcess);
    return (int)code;
}
