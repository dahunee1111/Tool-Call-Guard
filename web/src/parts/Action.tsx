import type { MouseEvent, ReactNode } from "react";
import { Link } from "react-router";
import styles from "./Action.module.css";
import { Icon } from "./Icon.tsx";
import type { Drawable } from "./icons.ts";

/** 글자 링크: 밑줄 친 굵은 글자와 끝의 화살표. 색과 글자 크기는 놓인 자리를 따른다. */
export function ArrowLink({ to, small = false, onClick, children }: { to: string; small?: boolean; onClick?: () => void; children: ReactNode }) {
  return (
    <Link className={styles.arrow} to={to} {...(onClick && { onClick })}>
      {children}
      <Icon of="onward" size={small ? 15 : 16} />
    </Link>
  );
}

interface ButtonProps {
  /** 글 앞의 기호. */
  before?: Drawable;
  /** 글 끝의 기호. */
  after?: Drawable;
  children: ReactNode;
}

/** 단추 모양의 링크. 주된 것은 먹색 바탕, 나머지는 흰 바탕이다. */
export function ButtonLink({ to, plain = false, before, after, children }: ButtonProps & { to: string; plain?: boolean }) {
  return (
    <Link className={[styles.button, plain && styles.plain].filter(Boolean).join(" ")} to={to}>
      {before && <Icon of={before} size={18} />}
      {children}
      {after && <Icon of={after} size={18} />}
    </Link>
  );
}

/** 사이트 밖으로 나가는 흰 단추. 끝에 바깥 링크 기호가 있다. */
export function OutsideButton({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a className={`${styles.button ?? ""} ${styles.plain ?? ""}`} href={href}>
      {children}
      <Icon of="outside" size={18} />
    </a>
  );
}

interface PressProps extends ButtonProps {
  /** 없으면 양식을 보내는 단추다. */
  onClick?: (event: MouseEvent<HTMLButtonElement>) => void;
  plain?: boolean;
  disabled?: boolean;
  /** 무엇을 누르는 것인지 알리는 요소들의 id. */
  describedBy?: string;
}

export function Button({ onClick, plain = false, disabled = false, describedBy, before, after, children }: PressProps) {
  return (
    <button
      type={onClick ? "button" : "submit"}
      className={[styles.button, plain && styles.plain].filter(Boolean).join(" ")}
      disabled={disabled}
      aria-describedby={describedBy}
      onClick={onClick}
    >
      {before && <Icon of={before} size={18} />}
      {children}
      {after && <Icon of={after} size={18} />}
    </button>
  );
}
