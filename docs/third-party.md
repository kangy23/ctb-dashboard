# 포함된 구성 요소

CTB Dashboard는 원본 프로젝트의 저작권 표시와 MIT 라이선스를 유지합니다. 소스를 재배포할 때는 라이선스 파일을 함께 보관하세요.

| 구성 요소 | 보관한 라이선스 |
| --- | --- |
| [CTB Dashboard 원본](https://github.com/kyuwon-shim-ARL/claude-ops/tree/main/ctb-dashboard) | [MIT](../LICENSE) |
| [Alpine.js CSP 3.15.11](https://github.com/alpinejs/alpine) | [MIT](../src/ctb_dashboard/static/vendor/ALPINE-LICENSE.txt) |
| [KaTeX와 글꼴](https://github.com/KaTeX/KaTeX) | [MIT](../src/ctb_dashboard/static/vendor/katex/LICENSE) |
| [Tailwind CSS 3.4.17](https://github.com/tailwindlabs/tailwindcss) | [MIT](../src/ctb_dashboard/static/vendor/TAILWIND-LICENSE.txt) |

화면의 공통 스타일은 미리 빌드돼 있습니다. 개발 중 유틸리티 클래스를 추가할 때만 저장소 루트에서 다음 명령을 실행하세요.

```bash
npx --yes tailwindcss@3.4.17 -c tools/tailwind.config.cjs -i tools/base.css -o src/ctb_dashboard/static/vendor/dashboard.min.css --minify
```
