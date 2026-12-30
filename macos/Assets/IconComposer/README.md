# Workbench Icon Composer 프로젝트

Mac 앱 아이콘의 Icon Composer 원본인 `Workbench.icon`입니다. Xcode 프로젝트가 이 파일을 참조하며, 앱 아이콘 이름은 `ASSETCATALOG_COMPILER_APPICON_NAME = Workbench`로 지정되어 있습니다.

레이어는 세 개이고 이미지는 `Workbench.icon/Assets/`에 있습니다.

| 레이어 | 파일 | 배율 |
|---|---|---:|
| 바탕판 | `Backplate.png` | 0.84 |
| 엠블럼 | `Emblem.png` | 0.62 |
| 청록 연결선 | `Teal-Connection.svg` | 0.62 |

이미지에 반사와 그림자가 이미 들어 있어서 레이어의 Liquid Glass 효과와 그룹의 specular·shadow는 끄고 배경은 투명하게 설정했습니다. 최종 마스크와 외곽 표현은 시스템이 따로 적용하므로, 화면에 보이는 아이콘은 원본 이미지와 픽셀 수준으로 같지 않습니다.

## 열기

Icon Composer를 설치한 뒤 저장소 루트에서 실행합니다.

```sh
open -a 'Icon Composer' 'macos/Assets/IconComposer/Workbench.icon'
```

## 따로 컴파일하기

앱을 빌드하면 아이콘도 함께 컴파일됩니다. 아이콘만 확인할 때는 다음 명령을 씁니다.

```sh
mkdir -p /private/tmp/workbench-icon-build
xcrun actool 'macos/Assets/IconComposer/Workbench.icon' \
  --compile /private/tmp/workbench-icon-build \
  --platform macosx --minimum-deployment-target 15.0 \
  --app-icon Workbench --output-format human-readable-text \
  --output-partial-info-plist /private/tmp/workbench-icon-build/icon-info.plist
```

공식 문서: [Icon Composer](https://developer.apple.com/kr/icon-composer/), [Creating your app icon using Icon Composer](https://developer.apple.com/documentation/xcode/creating-your-app-icon-using-icon-composer), [App icons HIG](https://developer.apple.com/design/human-interface-guidelines/app-icons)
