interface DemoBannerProps {
  isDemo?: boolean;
}

export function DemoBanner({ isDemo = true }: DemoBannerProps) {
  if (!isDemo) {
    return null;
  }
  return (
    <div className="demo-banner" role="note">
      ДЕМО-РЕЖИМ · Синтетические данные · Не является официальным сервисом Почты России
    </div>
  );
}
