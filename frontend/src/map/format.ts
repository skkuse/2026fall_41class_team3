/** 458 → "458m", 1240 → "1.2km". null이면 null (그 줄을 숨긴다). */
export function formatDistance(meters: number | null): string | null {
  if (meters === null) return null;
  if (meters < 1000) return `${Math.round(meters)}m`;
  return `${(meters / 1000).toFixed(1)}km`;
}

export function hasText(value: string | null | undefined): value is string {
  return typeof value === "string" && value.trim() !== "";
}

/**
 * 목록용 짧은 분류: 두 번째 단계. "음식점 > 카페 > 커피전문점 > 커피빈" → "카페".
 * 카카오 분류는 깊이가 2~5단계로 제각각이고 맨 끝이 브랜드 이름일 수 있어(공식 분류표는 공개되지 않음)
 * 기준이 일정한 두 번째 단계를 쓴다. 전체 경로는 장소 말풍선에 보인다 (사용자 결정 12-05).
 */
export function shortCategory(category: string | null): string | null {
  if (!hasText(category)) return null;
  const parts = category
    .split(">")
    .map((part) => part.trim())
    .filter((part) => part !== "");
  return parts[1] ?? parts[0] ?? null;
}

/** 카카오 장소 페이지 주소만 링크로 연다. */
export function isKakaoPlaceUrl(url: string): boolean {
  return /^https?:\/\/place\.map\.kakao\.com\/\d+$/.test(url);
}
