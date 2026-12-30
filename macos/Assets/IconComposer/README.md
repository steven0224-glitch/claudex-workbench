# Workbench Icon Composer 프로젝트 — 2026-10-02

기존 설치 앱의 `Workbench.icns`에서 iconutil로 추출한 1024px 투명 PNG를 **그대로 한 개 레이어로 가져온 편집 가능한 .icon 프로젝트**입니다. 원본 픽셀과 현재 설치 아이콘은 변경하지 않았습니다. 위치·크기·이미지 교체·재질·외관 설정을 Icon Composer에서 편집할 수 있습니다. Claude와 OpenAI 도형을 따로 분리한 원본 벡터는 없으므로 개별 도형을 수정하는 다층 프로젝트라고 주장하지 않습니다.

- 프로젝트: `Workbench.icon`
- 원본 보관: `original/Workbench-before-20261002.icns`, `original/Workbench-preserved-1024.png`
- 실제 렌더링: `previews/Workbench-default.png`, `previews/Workbench-dark.png`
- 실제 macOS 컴파일: `compiled/Assets.car`, `compiled/Workbench.icns`, `compiled/icon-info.plist`
- 저장소 프로젝트: `macos/Assets/IconComposer/Workbench.icon`

원본에 반사·그림자가 이미 들어 있으므로 레이어의 Liquid Glass 효과와 그룹 specular·shadow를 끄고 배경을 투명하게 설정했습니다. 다만 플랫폼 렌더러의 최종 마스크와 기본 외곽 표현은 별개이므로 기본/다크 출력은 원본과 픽셀 수준으로 동일하지 않습니다. 1.0배에서 보이던 넓은 추가 외곽을 줄이기 위해 Composer 배치만 1.05배로 조절했습니다. 1.065배는 원래 밝은 테두리까지 더 잘라내므로 채택하지 않았습니다. 기본/다크의 최종 1.05배 렌더링을 확인했으며 원본의 가장 끝 반사 픽셀은 시스템 마스크에서 일부 잘립니다. 외부 검정 배경을 제거한 원본 투명 영역은 프로젝트 자산에 보존됩니다. 현재 앱의 icns 교체와 Xcode 타깃 통합은 부모 작업에서 진행합니다. 시스템 효과를 온전히 활용하려면 장차 도형·배경·테두리를 분리한 실제 원본 아트워크가 필요합니다.

## 열기

현재 사용자가 받은 27.2 beta 2는 `/Volumes/Icon Composer/Icon Composer.app`에 마운트되어 있습니다. Xcode 내부에도 27.0이 있으며 `/Applications/Icon Composer.app`은 없습니다. 다음 열기 명령은 성공했습니다. GUI에서 변경·저장한 상태까지 자동으로 확인한 것은 아닙니다.

```sh
open -a '/Volumes/Icon Composer/Icon Composer.app' 'macos/Assets/IconComposer/Workbench.icon'
```

## 렌더링과 컴파일

27.2 ictool의 실제 기본/다크 렌더링, actool의 macOS 14 배포 대상 컴파일, assetutil의 읽기에 모두 성공했습니다. Assets.car에는 Workbench의 IconGroup·IconImageStack과 아이콘 이미지가 들어 있습니다. Xcode 통합 시 파일을 타깃 자산 컴파일에 포함하고 `ASSETCATALOG_COMPILER_APPICON_NAME = Workbench`로 설정합니다. actool의 부분 plist가 요구하는 이름은 `CFBundleIconName = Workbench`, `CFBundleIconFile = Workbench`입니다. 앱 코드는 수정하지 않았고 번들 통합은 별도입니다.

```sh
xcrun actool 'macos/Assets/IconComposer/Workbench.icon' \
  --compile /private/tmp/workbench-icon-build \
  --platform macosx --minimum-deployment-target 14.0 \
  --app-icon Workbench --output-format human-readable-text \
  --output-partial-info-plist /private/tmp/workbench-icon-build/icon-info.plist
```

컴파일 전에 출력 디렉터리를 생성합니다. 시스템 Dock/Finder의 외관별 최종 표시와 배포 앱 통합은 이 작업에서 검증하지 않았습니다.

공식 근거: [Icon Composer](https://developer.apple.com/kr/icon-composer/), [Creating your app icon using Icon Composer](https://developer.apple.com/documentation/xcode/creating-your-app-icon-using-icon-composer), [App icons HIG](https://developer.apple.com/design/human-interface-guidelines/app-icons). 프로젝트를 추가하면 기존 아이콘 자산보다 우선하고 이전 OS용 이미지도 생성되므로, 원본 유지가 중요하면 미리보기를 확인한 뒤 통합해야 합니다.
