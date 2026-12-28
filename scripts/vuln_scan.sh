#!/usr/bin/env bash
# Looks for known vulnerabilities in the dependencies, with OSV-Scanner and Trivy.
#
#   scripts/vuln_scan.sh            the lockfiles in the repository; fails on any vulnerability
#   scripts/vuln_scan.sh --gradle   the libraries that Gradle resolves (slow: it runs Gradle)
#   scripts/vuln_scan.sh --hook     the lockfiles being committed; warns, never fails
#                                   (called by the pre-commit hook)
#
# It only reports: updating is up to you. To accept a vulnerability, list it in
# osv-scanner.toml and .trivyignore.yaml, with the reason and an expiry date.
# Not covered: Gradle plugins and build tools, GitHub Actions (Dependabot sees those).
set -euo pipefail

# Trivy reads its options from TRIVY_* too: one left in the shell could turn a check off.
for variable in "${!TRIVY_@}"; do unset "$variable"; done

# To update a scanner change its version and checksum together, choosing a release at
# least 7 days old. The checksums are the ones GitHub shows next to the release files.
OSV_VERSION=2.7.1
OSV_SHA256=fb7dab19a8bd9bbe5c3189f09d4b7ee1820c9553a23bac202648a56efd2f6ee8
TRIVY_VERSION=0.77.0
TRIVY_SHA256=c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6

mode="${1:-}"
case "$mode" in
  '' | --gradle | --hook) ;;
  *) echo "Usage: $0 [--gradle|--hook]" >&2; exit 2 ;;
esac

cd "$(dirname "${BASH_SOURCE[0]}")/.."
ROOT="$PWD"
# Outside the repository, so that all projects share one download.
CACHE="${XDG_CACHE_HOME:-$HOME/.cache}/vuln-scan"
OSV="$CACHE/osv-scanner-$OSV_VERSION"
TRIVY="$CACHE/trivy-$TRIVY_VERSION"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
FILES="$TMP/files/repo"
mkdir -p "$FILES" "$CACHE"

# download <url> <sha256> <file>: the file is there only if the checksum is right.
download() {
  curl -fsSL --retry 3 --max-time 300 -o "$3" "$1" || return 1
  echo "$2  $3" | sha256sum --strict --check --status ||
    { echo "Wrong checksum: $1" >&2; rm -f "$3"; return 1; }
}

install_scanners() {
  if [[ -x "$OSV" && -x "$TRIVY" ]]; then return; fi
  [[ "$(uname -sm)" == "Linux x86_64" ]] || { echo "Only Linux x86_64 is supported." >&2; return 1; }
  echo "Downloading OSV-Scanner $OSV_VERSION and Trivy $TRIVY_VERSION..."
  download "https://github.com/google/osv-scanner/releases/download/v$OSV_VERSION/osv-scanner_linux_amd64" \
    "$OSV_SHA256" "$TMP/osv" || return 1
  download "https://github.com/aquasecurity/trivy/releases/download/v$TRIVY_VERSION/trivy_${TRIVY_VERSION}_Linux-64bit.tar.gz" \
    "$TRIVY_SHA256" "$TMP/trivy.tar.gz" || return 1
  tar -xzf "$TMP/trivy.tar.gz" -C "$TMP" trivy || return 1
  chmod +x "$TMP/osv" "$TMP/trivy"
  mv "$TMP/osv" "$OSV"
  mv "$TMP/trivy" "$TRIVY"
}

# Copies the lockfiles to $FILES: as staged for the hook, otherwise as they are on disk.
collect_lockfiles() {
  local file
  while IFS= read -r -d '' file; do
    if [[ "$mode" == --hook ]]; then
      git checkout-index --prefix="$FILES/" -- "$file"
    elif [[ -f "$file" ]]; then
      mkdir -p "$FILES/$(dirname "$file")"
      cp "$file" "$FILES/$file"
    fi
  done < <(git ls-files -z -- '*pubspec.lock' '*package-lock.json' '*pnpm-lock.yaml' \
    '*yarn.lock' '*uv.lock' '*poetry.lock' '*requirements*.txt' '*Cargo.lock' '*pom.xml')
}

# Writes to $FILES the libraries that end up in the app, in Gradle's lockfile format.
# Changes nothing in the project.
collect_gradle_libraries() {
  local dir="$ROOT" task=listLibraries out="$TMP/libraries"
  mkdir "$out"
  cat > "$TMP/libraries.gradle" <<'GRADLE'
allprojects {
    tasks.register('listLibraries') {
        doLast {
            def names = ['releaseRuntimeClasspath', 'runtimeClasspath', 'coreLibraryDesugaring']
            def lines = new TreeSet<String>()
            names.collect { project.configurations.findByName(it) }.findAll { it?.canBeResolved }.each { c ->
                def result = c.incoming.resolutionResult
                // A library that cannot be found must be an error, not a missing line.
                result.allDependencies.findAll { it instanceof org.gradle.api.artifacts.result.UnresolvedDependencyResult }.each {
                    throw new GradleException("Not resolved: ${it.attempted}", it.failure)
                }
                result.allComponents.collect { it.id }.findAll { it instanceof org.gradle.api.artifacts.component.ModuleComponentIdentifier }.each {
                    lines << "${it.group}:${it.module}:${it.version}=${c.name}".toString()
                }
            }
            new File(System.getenv('VULN_SCAN_OUT'), project.path.replace(':', '_') + '.txt').text = lines.join('\n') + '\n'
        }
    }
}
GRADLE
  if [[ -z "${ANDROID_HOME:-}" && -d "$HOME/Android/Sdk" ]]; then export ANDROID_HOME="$HOME/Android/Sdk"; fi
  local pubspec
  pubspec="$(git ls-files -- '*pubspec.yaml' | while read -r f; do
    if [[ -n "$(git ls-files -- "$(dirname "$f")/android")" ]]; then echo "$f"; fi; done | head -1)"
  if [[ -n "$pubspec" ]]; then
    # In a copy: Flutter rewrites files of the project, and writes the missing gradlew.
    mkdir "$TMP/copy"
    git ls-files -z | while IFS= read -r -d '' f; do if [[ -e "$f" ]]; then printf '%s\0' "$f"; fi; done |
      tar -c --null --verbatim-files-from -T - | tar -x -C "$TMP/copy"
    dir="$TMP/copy/$(dirname "$pubspec")"
    (cd "$dir" && flutter pub get && flutter build apk --release --config-only) || return 1
    dir="$dir/android"
    task=:app:listLibraries
  fi
  (cd "$dir" && VULN_SCAN_OUT="$out" ./gradlew --quiet --no-configuration-cache \
    -PskipDependencyChecks=true --init-script "$TMP/libraries.gradle" "$task") || return 1
  mkdir "$FILES/gradle"
  cat "$out"/*.txt | sed '/^$/d' | sort -u > "$FILES/gradle/gradle.lockfile"
  [[ -s "$FILES/gradle/gradle.lockfile" ]] || { echo "Gradle listed no libraries: nothing was checked." >&2; return 1; }
  echo "Libraries from Gradle: $(cut -d= -f1 "$FILES/gradle/gradle.lockfile" | sort -u | wc -l)"
}

# scan: 0 clean, 1 vulnerabilities found, 2 not checked.
scan() {
  local osv=(scan source) trivy=(fs --quiet --scanners vuln --include-dev-deps --exit-code 3
    --disable-telemetry --skip-version-check --cache-dir "$CACHE/trivy-cache")
  if [[ -e osv-scanner.toml ]]; then osv+=(--config "$ROOT/osv-scanner.toml"); fi
  if [[ -e .trivyignore.yaml ]]; then trivy+=(--ignorefile "$ROOT/.trivyignore.yaml"); fi
  local file
  while IFS= read -r -d '' file; do osv+=(-L "$file"); done < <(find "$FILES" -type f -print0)

  # At the same time, and both to the end, to see everything at once. Not from the
  # repository root, where Trivy would also read trivy.yaml and .trivyignore.
  local osv_status=0 trivy_status=0 pid
  (cd "$TMP" && exec timeout 300 "$OSV" "${osv[@]}") > "$TMP/osv.log" 2>&1 & pid=$!
  (cd "$TMP" && exec timeout 300 "$TRIVY" "${trivy[@]}" "$TMP/files") > "$TMP/trivy.log" 2>&1 || trivy_status=$?
  wait "$pid" || osv_status=$?

  local result=0
  if [[ $osv_status -ne 0 ]]; then echo "== OSV-Scanner"; sed "s|$FILES/||g; s|${FILES#/}/||g" "$TMP/osv.log"; fi
  if [[ $trivy_status -ne 0 ]]; then echo "== Trivy"; cat "$TMP/trivy.log"; fi
  if [[ $osv_status -eq 1 || $trivy_status -eq 3 ]]; then result=1; fi
  if [[ $osv_status -gt 1 ]]; then echo "OSV-Scanner could not check (exit $osv_status)." >&2; result=2; fi
  if [[ $trivy_status -ne 0 && $trivy_status -ne 3 ]]; then echo "Trivy could not check (exit $trivy_status)." >&2; result=2; fi
  return "$result"
}

check() {
  if [[ "$mode" == --gradle ]]; then
    collect_gradle_libraries || return 2
  else
    collect_lockfiles || return 2
    if [[ -z "$(find "$FILES" -type f -print -quit)" ]]; then
      return 3
    fi
  fi
  install_scanners || return 2
  scan
}

status=0
check || status=$?
case "$status" in
  0) echo "Vulnerabilities: none known." ;;
  3)
    # Not a failure: Gradle projects have no lockfile, and --gradle checks them.
    echo "Vulnerabilities: no lockfiles here, nothing checked. For Gradle libraries: $0 --gradle"
    exit 0
    ;;
  1) echo "VULNERABILITIES FOUND: see the list above. Whether to update is your decision." ;;
  *) echo "VULNERABILITIES NOT CHECKED: see the error above." ;;
esac
if [[ "$mode" == --hook ]]; then
  if [[ $status -ne 0 ]]; then echo "The commit goes on anyway."; fi
  exit 0
fi
exit "$status"
