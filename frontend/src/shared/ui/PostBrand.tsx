const letterDelays = [0, 54, 108, 162, 216, 290, 344, 398, 452, 506, 560];

export function PostBrand() {
  return (
    <div className="post-brand">
      <svg className="post-brand-logo" role="img" aria-label="Почта России" viewBox="0 0 269 39" width="269" height="39">
        {letterDelays.map((delay, index) => (
          <use key={delay} href={`/brand/russian-post.svg#letter-${index + 1}`}
            style={{ animationDelay: `${delay}ms, ${-index * 460}ms` }} />
        ))}
      </svg>
      <span className="post-brand-divider" aria-hidden="true" />
      <div className="post-brand-product">
        <span className="post-brand-name">Энергоконтроль</span>
        <span className="post-brand-caption">Управление сетью отделений</span>
      </div>
    </div>
  );
}
