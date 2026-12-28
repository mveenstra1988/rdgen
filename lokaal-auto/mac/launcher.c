/* Native startpunt van VIT AI system. Een los shellscript als app-binary start op
   Apple Silicon onder Rosetta, en dan blijft het Chrome-venster hangen. */
#include <libgen.h>
#include <limits.h>
#include <mach-o/dyld.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

int main(void) {
  char raw[PATH_MAX];
  char exe[PATH_MAX];
  char script[PATH_MAX];
  uint32_t size = sizeof(raw);
  if (_NSGetExecutablePath(raw, &size) != 0 || realpath(raw, exe) == NULL) {
    return 1;
  }
  char *macos = dirname(exe);
  char contents[PATH_MAX];
  snprintf(contents, sizeof(contents), "%s", macos);
  snprintf(script, sizeof(script), "%s/Resources/start-app.sh", dirname(contents));
  execl("/bin/bash", "bash", script, (char *)NULL);
  perror("VIT AI system");
  return 1;
}
