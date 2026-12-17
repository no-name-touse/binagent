import { useState } from "react";
import { Eye, EyeOff, LockKeyhole } from "lucide-react";

export default function PasswordField({
  id,
  label,
  value,
  onChange,
  disabled,
  autoComplete = "new-password",
  minLength = 8,
}: {
  id: string;
  label: string;
  value: string;
  onChange: (value: string) => void;
  disabled: boolean;
  autoComplete?: "new-password" | "current-password";
  minLength?: number;
}) {
  const [visible, setVisible] = useState(false);
  return (
    <>
      <label htmlFor={id}>{label}</label>
      <div className="input-wrap password-input">
        <LockKeyhole size={18} />
        <input
          id={id}
          type={visible ? "text" : "password"}
          value={value}
          onChange={(event) => onChange(event.target.value)}
          required
          minLength={minLength}
          maxLength={128}
          autoComplete={autoComplete}
          disabled={disabled}
          placeholder={
            autoComplete === "new-password"
              ? label === "确认密码"
                ? "请再次输入密码"
                : "请设置密码"
              : "输入你的登录密码"
          }
        />
        <button
          type="button"
          className="password-visibility"
          aria-label={`${visible ? "隐藏" : "显示"}${label}`}
          aria-pressed={visible}
          disabled={disabled}
          onClick={() => setVisible(!visible)}
        >
          {visible ? <EyeOff size={17} /> : <Eye size={17} />}
        </button>
      </div>
    </>
  );
}
