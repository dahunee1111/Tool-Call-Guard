import styles from "./Plate.module.css";

/** 번호판. */
export function Plate({ number }: { number: number }) {
  return (
    <div className={styles.plate} data-fixed="plate">
      {number}
    </div>
  );
}
