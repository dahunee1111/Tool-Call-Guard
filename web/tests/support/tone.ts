/** "다"로 끝나는데 "니다"로 끝나지 않는 문장의 마지막 낱말들. 한다체로 남은 문장을 찾는다. */
export const plainEndings = (text: string) => [...text.matchAll(/[가-힣]*다(?=[.!?]|["')]?\s*(?:\n|$))/g)].map(([word]) => word).filter((word) => !word.endsWith("니다"));
