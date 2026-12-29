import type { At } from "../display/at.ts";
import { clip } from "../display/messages.ts";
import { paragraphsOf, piecesOf, type Piece } from "../display/translated.ts";
import styles from "./Translated.module.css";

/** 한국어로 옮긴 글. 굵게, 목록 기호, 고정폭만 꾸민다. */
export function Translated({ at, as }: { at: At<string>; as: "korean" | "koreanClipped" }) {
  return (
    <span data-at={at.path} data-as={as}>
      <Pieces text={as === "korean" ? at.value : (clip(at.value) ?? at.value)} />
    </span>
  );
}

/** 문단마다 한 덩어리로 쓰는 옮긴 글. 문단 사이의 빈 줄은 글자로 남고, 간격은 모양이 정한다. */
export function TranslatedParagraphs({ at }: { at: At<string> }) {
  return (
    <div className={styles.paragraphs} data-at={at.path} data-as="korean">
      {paragraphsOf(at.value).map((text, i) => [
        i > 0 && "\n\n",
        <div key={i}>
          <Pieces text={text} />
        </div>,
      ])}
    </div>
  );
}

function Pieces({ text }: { text: string }) {
  return piecesOf(text).map((piece, i) => <Look key={i} piece={piece} />);
}

function Look({ piece: { text, bold, code } }: { piece: Piece }) {
  const written = code ? <Code text={text} /> : text;
  return bold ? <b>{written}</b> : written;
}

/** 밑줄 뒤에서만 줄을 바꾼다. */
function Code({ text }: { text: string }) {
  return (
    <code className={styles.code}>
      {text.split(/(?<=_)/).map((part, i) => (
        <span key={i}>
          {i > 0 && <wbr />}
          {part}
        </span>
      ))}
    </code>
  );
}
