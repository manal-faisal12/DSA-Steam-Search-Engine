// An original little game-pad character. Its face reacts to the search: idle, searching, found, none.
const MOUTHS = {
  idle: <path d="M70 84 Q80 90 90 84" />,
  searching: <circle cx="80" cy="85" r="3.5" />,
  found: <path d="M67 81 Q80 98 93 81" />,
  none: <path d="M70 89 Q80 82 90 89" />,
};

export default function Mascot({ mood = "idle" }) {
  return (
    <div className={`mascot mood-${mood}`} aria-hidden="true">
      <span className="float f1" /><span className="float f2" /><span className="float f3" /><span className="float f4" />
      <svg viewBox="0 0 160 150" className="mascot-art">
        <g className="mascot-body">
          <line x1="80" y1="38" x2="80" y2="20" stroke="var(--lime)" strokeWidth="3" strokeLinecap="round" />
          <circle className="antenna" cx="80" cy="15" r="5" fill="var(--lime)" />
          <path
            d="M28 58 Q28 38 54 38 H106 Q132 38 132 58 L142 112 Q145 138 122 138 Q106 138 99 120 H61 Q54 138 38 138 Q15 138 18 112 Z"
            fill="var(--panel-2)" stroke="var(--lime)" strokeWidth="3" strokeLinejoin="round"
          />
          <rect x="46" y="50" width="68" height="44" rx="9" fill="var(--base)" stroke="var(--violet)" strokeWidth="2.5" />
          <rect className="eye" x="61" y="64" width="9" height="13" rx="2" fill="var(--lime)" />
          <rect className="eye" x="90" y="64" width="9" height="13" rx="2" fill="var(--lime)" />
          <g className="mouth" fill="none" stroke="var(--lime)" strokeWidth="3" strokeLinecap="round">{MOUTHS[mood] || MOUTHS.idle}</g>
          <path d="M40 108 h14 M47 101 v14" stroke="var(--violet)" strokeWidth="5" strokeLinecap="round" />
          <circle cx="112" cy="106" r="6" fill="var(--violet)" />
          <circle cx="124" cy="116" r="6" fill="var(--lime)" />
        </g>
      </svg>
    </div>
  );
}
