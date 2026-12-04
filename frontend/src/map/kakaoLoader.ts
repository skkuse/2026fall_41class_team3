const sdkUrl = "https://dapi.kakao.com/v2/maps/sdk.js";
const timeoutMs = 10_000;

let pending: Promise<typeof kakao.maps> | null = null;

/**
 * 카카오 지도 SDK를 한 번만 불러온다. autoload=false로 스크립트를 넣은 뒤
 * kakao.maps.load()가 끝나면 resolve한다. 실패하면 다시 시도할 수 있게 비운다.
 */
export function loadKakaoMaps(): Promise<typeof kakao.maps> {
  if (pending) return pending;

  pending = new Promise<typeof kakao.maps>((resolve, reject) => {
    const key: string | undefined = import.meta.env.VITE_KAKAO_JS_KEY;
    if (!key) {
      reject(
        new Error(
          "VITE_KAKAO_JS_KEY가 설정되지 않았습니다 (frontend/.env). 값을 넣은 뒤 dev 서버를 다시 켜 주세요.",
        ),
      );
      return;
    }

    const script = document.createElement("script");
    const fail = (message: string) => {
      window.clearTimeout(timer);
      script.remove();
      reject(new Error(message));
    };
    // 허용 도메인이 등록되지 않았으면 load 콜백이 오지 않을 수 있다.
    const timer = window.setTimeout(
      () =>
        fail(
          `지도를 불러오지 못했습니다. 카카오 JS 키와 허용 도메인(${window.location.origin})을 확인해 주세요.`,
        ),
      timeoutMs,
    );

    script.src = `${sdkUrl}?appkey=${encodeURIComponent(key)}&autoload=false`;
    script.async = true;
    // 키가 틀리거나 허용 도메인이 등록되지 않았으면 카카오가 401로 거부해서 여기로 온다.
    script.onerror = () =>
      fail(
        `카카오 지도 스크립트를 불러오지 못했습니다. 카카오 JS 키와 허용 도메인(${window.location.origin}) 등록을 확인해 주세요. 인터넷 연결이나 광고 차단 확장 프로그램이 원인일 수도 있습니다.`,
      );
    script.onload = () => {
      const maps = window.kakao?.maps;
      if (!maps) {
        fail("카카오 지도 스크립트가 올바르게 실행되지 않았습니다.");
        return;
      }
      maps.load(() => {
        window.clearTimeout(timer);
        resolve(maps);
      });
    };
    document.head.append(script);
  }).catch((error: unknown) => {
    pending = null;
    throw error;
  });

  return pending;
}
