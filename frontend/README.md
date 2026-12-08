# 캘린더 로컬 백엔드 연동

저장소 루트에 `.venv/`가 있고, `backend/.env`의 DB와 이미지 경로에 로컬 데이터가 준비된 상태를 기준으로 한다.
패키지는 `frontend/`에서 `npm ci`로 설치한다.

PowerShell 터미널 두 개를 사용한다. 백엔드는 `backend/`에서 실행한다.

```powershell
..\.venv\Scripts\python.exe -m flask --app app run --host 127.0.0.1 --port 5000 --no-reload
```

프론트엔드는 `frontend/`에서 실행한다.

```powershell
$env:VITE_CALENDAR_USE_API = 'true'
npm.cmd run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

`http://127.0.0.1:5173/`의 **학과 일정 → 학과 선택 → 소프트웨어융합대학 → 소프트웨어학과**에서 저장된 일정을 확인한다.
비로그인 상태의 최초 화면은 빈 캘린더이며 학과를 직접 선택할 수 있다.

- `VITE_CALENDAR_USE_API=true`이면 실제 조회 API를 사용한다. 이 설정이 없으면 기존 예시 데이터 모드다.
- `/api` 요청은 Vite 개발 프록시가 `127.0.0.1:5000`으로 전달한다. 일정의 상대 이미지 URL도 같은 프록시를 사용한다.
- 최초 조회와 학과 변경 때 기준 월 앞뒤 2개월을 조회한다. 월 이동만으로는 재조회하지 않으며, 받은 범위를 벗어나면 안내를 표시한다.
- `feat/google-calendar`에서는 상세 화면의 Google Calendar 추가 버튼을 연결했다. 실제 일정 모드에서 기존 서비스 로그인을 확인하고 Google 연결·등록 API를 호출한다. 예시 일정은 등록하지 않는다.
- Google Cloud 설정과 실제 계정 검증은 아직 대기 상태다. 설정·응답·복귀 방식은 [Google 연동 안내](../backend/google_calendar/README.md)를 따른다.
- 로컬 DB와 이미지 파일은 Git에 포함하지 않는다. 서버 배포 시 DB와 이미지 저장 경로, `/api` 전달 설정을 별도로 준비한다.

# React + TypeScript + Vite

This template provides a minimal setup to get React working in Vite with HMR and some ESLint rules.

Currently, two official plugins are available:

- [@vitejs/plugin-react](https://github.com/vitejs/vite-plugin-react/blob/main/packages/plugin-react) uses [Oxc](https://oxc.rs)
- [@vitejs/plugin-react-swc](https://github.com/vitejs/vite-plugin-react/blob/main/packages/plugin-react-swc) uses [SWC](https://swc.rs/)

## React Compiler

The React Compiler is not enabled on this template because of its impact on dev & build performances. To add it, see [this documentation](https://react.dev/learn/react-compiler/installation).

## Expanding the ESLint configuration

If you are developing a production application, we recommend updating the configuration to enable type-aware lint rules:

```js
export default defineConfig([
  globalIgnores(['dist']),
  {
    files: ['**/*.{ts,tsx}'],
    extends: [
      // Other configs...

      // Remove tseslint.configs.recommended and replace with this
      tseslint.configs.recommendedTypeChecked,
      // Alternatively, use this for stricter rules
      tseslint.configs.strictTypeChecked,
      // Optionally, add this for stylistic rules
      tseslint.configs.stylisticTypeChecked,

      // Other configs...
    ],
    languageOptions: {
      parserOptions: {
        project: ['./tsconfig.node.json', './tsconfig.app.json'],
        tsconfigRootDir: import.meta.dirname,
      },
      // other options...
    },
  },
])

```

You can also install [eslint-plugin-react-x](https://npmx.dev/package/eslint-plugin-react-x) and [eslint-plugin-react-dom](https://npmx.dev/package/eslint-plugin-react-dom) for React-specific lint rules:

```js
// eslint.config.js
import reactX from 'eslint-plugin-react-x'
import reactDom from 'eslint-plugin-react-dom'

export default defineConfig([
  globalIgnores(['dist']),
  {
    files: ['**/*.{ts,tsx}'],
    extends: [
      // Other configs...
      // Enable lint rules for React
      reactX.configs['recommended-typescript'],
      // Enable lint rules for React DOM
      reactDom.configs.recommended,
    ],
    languageOptions: {
      parserOptions: {
        project: ['./tsconfig.node.json', './tsconfig.app.json'],
        tsconfigRootDir: import.meta.dirname,
      },
      // other options...
    },
  },
])

```
