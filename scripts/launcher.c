/* Resolve from the binary, so a desktop entry or an MCP client can start it from any cwd. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/stat.h>
#include <limits.h>

int main(int argc, char **argv) {
    char root[PATH_MAX], python[PATH_MAX], script[PATH_MAX], ca[PATH_MAX];
    ssize_t n = readlink("/proc/self/exe", root, sizeof(root));
    if (n < 1 || n >= (ssize_t)sizeof(root)) return 1;
    root[n] = '\0';
    char *name = strrchr(root, '/');
    if (!name) return 1;
    *name++ = '\0';
    const char *entry = strcmp(name, "MoectMCP") == 0 ? "mcp_server.pyc" : "app.pyc";
    if (snprintf(python, sizeof(python), "%s/runtime/bin/python3.12", root) >= PATH_MAX ||
        snprintf(script, sizeof(script), "%s/app/%s", root, entry) >= PATH_MAX) return 1;
    umask(0077);
    setenv("MOECT_HOME", root, 1);
    if (access("/etc/ssl/certs/ca-certificates.crt", R_OK) == 0) {
        setenv("SSL_CERT_FILE", "/etc/ssl/certs/ca-certificates.crt", 0);
    } else if (snprintf(ca, sizeof(ca), "%s/runtime/lib/python3.12/site-packages/certifi/cacert.pem", root) < PATH_MAX) {
        setenv("SSL_CERT_FILE", ca, 0);
    }
    const char *unset[] = {"QT_PLUGIN_PATH","QT_QPA_PLATFORM_PLUGIN_PATH","QTWEBENGINEPROCESS_PATH",
        "QTWEBENGINE_RESOURCES_PATH","QTWEBENGINE_LOCALES_PATH", NULL};
    for (int i=0; unset[i]; i++) unsetenv(unset[i]);
    char **args = calloc((size_t)argc+6, sizeof(*args));
    if (!args) return 1;
    args[0] = python;
    args[1] = "-EsB";
    args[2] = "-X";
    args[3] = "utf8";
    args[4] = script;
    for (int i=1; i<argc; i++) args[i+4] = argv[i];
    execv(python, args);
    perror("Moect");
    return 1;
}
