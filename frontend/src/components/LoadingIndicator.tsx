type Props = {
  label: string;
  className?: string;
};

export default function LoadingIndicator({ label, className }: Props) {
  return (
    <div role="status" className={`grid place-items-center ${className ?? ""}`}>
      <span
        className="relative block size-8 text-primary motion-safe:animate-[spin_900ms_steps(8)_infinite]"
        aria-hidden="true"
      >
        {Array.from({ length: 8 }, (_, index) => (
          <span
            key={index}
            className="absolute top-0 left-1/2 h-2.5 w-1.5 origin-[center_1rem] rounded-full bg-current"
            style={{
              transform: `translateX(-50%) rotate(${index * 45}deg)`,
              opacity: 1 - index * 0.1,
            }}
          />
        ))}
      </span>
      <span className="sr-only">{label}</span>
    </div>
  );
}
