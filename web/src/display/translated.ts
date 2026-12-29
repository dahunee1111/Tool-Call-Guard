/** 한국어로 옮긴 글의 꾸밈 (docs/design-reference/README.md "옮긴 글과 영어 원문"). 굵게, 목록 기호, 고정폭 셋만 하고 나머지 글자는 그대로 둔다. */

export interface Piece {
  text: string;
  bold: boolean;
  code: boolean;
}

/** 꾸밈 기호를 빼고 조각으로 나눈다. 짝이 없는 기호는 글의 끝에서 닫힌 것으로 본다 (긴 글을 자른 자리). */
export function piecesOf(text: string): Piece[] {
  const pieces: Piece[] = [];
  let [bold, code] = [false, false];
  for (const part of text.replace(/^([ \t]*)- /gm, "$1• ").split(/(\*\*|`)/)) {
    if (part === "**") bold = !bold;
    else if (part === "`") code = !code;
    else if (part !== "") pieces.push({ text: part, bold, code });
  }
  return pieces;
}

/** 꾸민 뒤에 화면에 남는 글자. */
export const plainOf = (text: string) => piecesOf(text).map((piece) => piece.text).join("");

/** 빈 줄로 나눈 문단. */
export const paragraphsOf = (text: string) => text.split(/\n{2,}/);
