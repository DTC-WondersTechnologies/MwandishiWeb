import React from 'react';

export default function FileDrop({
  accept = 'application/pdf',
  title,
  hint,
  icon = 'ti-cloud-upload',
  onFile,
  onFiles,
  multiple = false,
  disabled = false,
  compact = false,
}) {
  const inputRef = React.useRef(null);
  const [over, setOver] = React.useState(false);

  const pick = () => {
    if (!disabled) inputRef.current?.click();
  };

  const handleFiles = (files) => {
    if (disabled || !files) return;
    const list = Array.from(files);
    if (!list.length) return;
    if (multiple && onFiles) onFiles(list);
    else if (onFile) onFile(list[0]);
  };

  return (
    <div
      className={`studio-drop${over ? ' is-over' : ''}${compact ? ' studio-drop-compact' : ''}${disabled ? ' is-disabled' : ''}`}
      role="button"
      tabIndex={0}
      onClick={pick}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          pick();
        }
      }}
      onDragOver={(e) => {
        e.preventDefault();
        if (!disabled) setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setOver(false);
        handleFiles(e.dataTransfer.files);
      }}
    >
      <input
        ref={inputRef}
        type="file"
        accept={accept}
        multiple={multiple}
        hidden
        onChange={(e) => {
          handleFiles(e.target.files);
          e.target.value = '';
        }}
      />
      <i className={`ti ${icon}`} aria-hidden="true"></i>
      <strong>{title}</strong>
      {hint ? <span>{hint}</span> : null}
    </div>
  );
}
