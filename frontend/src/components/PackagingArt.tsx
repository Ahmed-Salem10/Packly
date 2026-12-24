import { cx } from "./ui";

const LOGO = "/images/brand/packly-logo-120.png";

/** Packly's own drawing for the banners: a carton, a paper bag and a cup. Decoration only. */
export function PackagingArt({ only, className }: { only?: "box"; className?: string }) {
  return (
    <svg
      viewBox={only ? "0 30 230 175" : "0 0 400 205"}
      aria-hidden="true"
      focusable="false"
      className={cx("block", className)}
    >
      <ellipse cx={only ? 115 : 195} cy="194" rx={only ? 105 : 190} ry="9" fill="#020a1c" opacity=".45" />
      {/* carton */}
      <path d="M12 78 122 92v104L12 176z" fill="#d9a06a" />
      <path d="m122 92 92-16v98l-92 22z" fill="#b97f4c" />
      <path d="m12 78 96-20 106 18-92 16z" fill="#ebbb89" />
      <path d="m56 68.500 106 17.500 14-2.500L72 65.500z" fill="#f6d3ab" />
      <path d="m162 86 14-2.500v24l-14 3z" fill="#cf9862" />
      <image href={LOGO} x="38" y="104" width="56" height="60" transform="skewY(7) translate(0 -8)" />
      {!only && (
        <>
          {/* paper bag */}
          <path d="M252 46c0-34 44-34 44 0" fill="none" stroke="#8f5f35" strokeWidth="5" strokeLinecap="round" />
          <path d="M224 46h84l8 148h-96z" fill="#cf9560" />
          <path d="m308 46 22 12 4 124-18 12z" fill="#a66f3f" />
          <path d="M224 46h84v9h-84.500z" fill="#e4b07c" />
          <image href={LOGO} x="243" y="88" width="50" height="54" />
          {/* cup */}
          <path d="M334 98h54l-7 96h-40z" fill="#f3f7fc" />
          <path d="M372 98h16l-7 96h-14z" fill="#cbd8e8" />
          <path d="M329 84h64l2 15h-68z" fill="#16243c" />
          <path d="M336 75h50l4 10h-58z" fill="#22365a" />
          <image href={LOGO} x="345" y="122" width="32" height="35" />
        </>
      )}
    </svg>
  );
}
