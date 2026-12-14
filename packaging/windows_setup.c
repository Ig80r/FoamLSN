#include <windows.h>
#include <shellapi.h>
#include <wchar.h>

#define BUFFER 32768

static DWORD run(const wchar_t *program, wchar_t *command, const wchar_t *directory) {
    STARTUPINFOW startup = {0};
    PROCESS_INFORMATION process = {0};
    startup.cb = sizeof(startup);
    if (!CreateProcessW(program, command, NULL, NULL, FALSE, CREATE_NO_WINDOW,
                        NULL, directory, &startup, &process)) {
        return GetLastError();
    }
    CloseHandle(process.hThread);
    WaitForSingleObject(process.hProcess, INFINITE);
    DWORD code = 1;
    GetExitCodeProcess(process.hProcess, &code);
    CloseHandle(process.hProcess);
    return code;
}

static BOOL unpack_archive(HINSTANCE app, const wchar_t *directory) {
    HRSRC resource = FindResourceW(app, MAKEINTRESOURCEW(101), RT_RCDATA);
    HGLOBAL content = resource ? LoadResource(app, resource) : NULL;
    const void *bytes = content ? LockResource(content) : NULL;
    DWORD size = resource ? SizeofResource(app, resource) : 0;
    if (!bytes || !size) {
        return FALSE;
    }
    HANDLE archive = CreateFileW(L"payload.zip", GENERIC_WRITE, 0, NULL, CREATE_NEW, FILE_ATTRIBUTE_NORMAL, NULL);
    if (archive == INVALID_HANDLE_VALUE) {
        return FALSE;
    }
    DWORD written = 0;
    BOOL saved = WriteFile(archive, bytes, size, &written, NULL);
    CloseHandle(archive);
    if (!saved || written != size) {
        return FALSE;
    }
    wchar_t tar[MAX_PATH];
    UINT length = GetSystemDirectoryW(tar, MAX_PATH);
    if (!length || length >= MAX_PATH - 9) {
        return FALSE;
    }
    wcscat(tar, L"\\tar.exe");
    wchar_t command[] = L"tar.exe -xf payload.zip";
    return run(tar, command, directory) == 0;
}

int WINAPI wWinMain(HINSTANCE app, HINSTANCE previous, PWSTR arguments, int show) {
    wchar_t temp[MAX_PATH], directory[MAX_PATH + 1] = {0};
    DWORD length = GetTempPathW(MAX_PATH, temp);
    if (!length || length >= MAX_PATH || !GetTempFileNameW(temp, L"FMS", 0, directory) ||
        !DeleteFileW(directory) || !CreateDirectoryW(directory, NULL)) {
        MessageBoxW(NULL, L"Não foi possível criar a pasta temporária.", L"Instalar FoamStudio", MB_ICONERROR);
        return 1;
    }
    wchar_t original[BUFFER];
    length = GetCurrentDirectoryW(BUFFER, original);
    DWORD code = 1;
    BOOL smoke = wcscmp(arguments, L"--smoke-test") == 0;
    if (length && length < BUFFER && SetCurrentDirectoryW(directory)) {
        if (unpack_archive(app, directory)) {
            wchar_t python[MAX_PATH + 32];
            swprintf(python, MAX_PATH + 32, L"%ls\\runtime\\pythonw.exe", directory);
            wchar_t command[100];
            swprintf(command, 100, L"pythonw.exe -m foamstudio.windows_setup%ls", smoke ? L" --smoke-test" : L"");
            code = run(python, command, directory);
        }
        if (!SetCurrentDirectoryW(original) || wcscmp(original, directory) == 0) {
            GetWindowsDirectoryW(temp, MAX_PATH);
            SetCurrentDirectoryW(temp);
        }
    }
    SHFILEOPSTRUCTW cleanup = {0};
    cleanup.wFunc = FO_DELETE;
    cleanup.pFrom = directory;
    cleanup.fFlags = FOF_NOCONFIRMATION | FOF_NOERRORUI | FOF_SILENT;
    SHFileOperationW(&cleanup);
    if (code && !smoke) {
        MessageBoxW(NULL, L"Não foi possível abrir o instalador. Baixe o arquivo novamente e tente de novo.",
                    L"Instalar FoamStudio", MB_ICONERROR);
    }
    return (int) code;
}
