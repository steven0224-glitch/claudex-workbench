#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
mode="${1:-}"
if [[ "$mode" == --build-only ]]; then shift; fi
app="${1:-$HOME/Applications/Claudex Workbench.app}"
build="$root/.local/macos-build"
mkdir -p "$build"
/usr/bin/xcodebuild -project "$root/macos/ClaudexWorkbench.xcodeproj" -scheme ClaudexWorkbench -configuration Release -derivedDataPath "$build/DerivedData" "CLAUDEX_ROOT=$root" CODE_SIGNING_ALLOWED=NO build
built="$build/DerivedData/Build/Products/Release/Claudex Workbench.app"
# Xcode compiles the Composer asset and generates the legacy macOS icon together.
[[ -s "$built/Contents/Resources/Assets.car" && -s "$built/Contents/Resources/Workbench.icns" ]]
[[ "$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIconName' "$built/Contents/Info.plist")" == Workbench ]]
/usr/bin/codesign --force --sign - "$built"
"$built/Contents/MacOS/Workbench" --self-check
if [[ "$mode" == --build-only ]]; then
  printf 'Built: %s\n' "$built"
  exit 0
fi
mkdir -p "$(dirname "$app")"
staged="${app}.native-staged-$$"
/usr/bin/ditto "$built" "$staged"
/usr/bin/codesign --verify --strict "$staged"
backup=""
if [[ -d "$app" ]]; then
  backup="$build/before-native-$(date +%Y%m%d-%H%M%S).app"
  /usr/bin/ditto "$app" "$backup"
  mv "$app" "${app}.native-replaced-$$"
fi
if ! mv "$staged" "$app" || ! /usr/bin/codesign --verify --strict "$app"; then
  if [[ -d "${app}.native-replaced-$$" ]]; then
    mv "$app" "${app}.native-failed-$$" 2>/dev/null || true
    mv "${app}.native-replaced-$$" "$app"
  fi
  exit 1
fi
if [[ -d "${app}.native-replaced-$$" ]]; then
  # Preserve the replaced bundle; the dated backup is also retained.
  mv "${app}.native-replaced-$$" "$build/replaced-native-$(date +%Y%m%d-%H%M%S).app"
fi
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f "$app"
printf 'Installed: %s\n' "$app"
