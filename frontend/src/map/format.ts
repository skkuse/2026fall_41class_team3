/** 458 → "458m", 1240 → "1.2km". null이면 null (그 줄을 숨긴다). */
export function formatDistance(meters: number | null): string | null {
  if (meters === null) return null;
  if (meters < 1000) return `${Math.round(meters)}m`;
  return `${(meters / 1000).toFixed(1)}km`;
}

export function hasText(value: string | null | undefined): value is string {
  return typeof value === "string" && value.trim() !== "";
}

/** "음식점 > 카페 > 커피전문점" → "커피전문점" (목록에서 짧게 보일 때) */
export function shortCategory(category: string | null): string | null {
  if (!hasText(category)) return null;
  const parts = category.split(">").map((part) => part.trim());
  return parts[parts.length - 1] || category;
}

/** 카카오 장소 페이지 주소만 링크로 연다. */
export function isKakaoPlaceUrl(url: string): boolean {
  return /^https?:\/\/place\.map\.kakao\.com\/\d+$/.test(url);
}
