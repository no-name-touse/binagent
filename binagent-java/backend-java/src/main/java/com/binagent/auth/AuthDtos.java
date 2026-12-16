package com.binagent.auth;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;

import java.time.Instant;

public final class AuthDtos {

    private AuthDtos() {}

    public static String normalizeQqEmail(String raw) {
        String email = raw == null ? "" : raw.trim().toLowerCase();
        if (!email.matches("^[a-z0-9][a-z0-9._+-]{0,63}@qq\\.com$")) {
            throw new IllegalArgumentException("请输入有效的 QQ 邮箱（@qq.com）");
        }
        return email;
    }

    public record EmailInput(
            @NotBlank @Size(max = 254)
            @Pattern(regexp = "(?i)^\\s*[a-z0-9][a-z0-9._+-]{0,63}@qq\\.com\\s*$", message = "请输入有效的 QQ 邮箱（@qq.com）")
            String email
    ) {
        public String normalizedEmail() {
            return email.trim().toLowerCase();
        }
    }

    public record LoginInput(
            @NotBlank @Size(max = 254)
            @Pattern(regexp = "(?i)^\\s*[a-z0-9][a-z0-9._+-]{0,63}@qq\\.com\\s*$", message = "请输入有效的 QQ 邮箱（@qq.com）")
            String email,
            @NotBlank @Pattern(regexp = "^[0-9]{6}$", message = "验证码必须为 6 位数字")
            String code
    ) {
        public String normalizedEmail() {
            return email.trim().toLowerCase();
        }
    }

    public record PasswordInput(
            @NotBlank @Size(min = 8, max = 128, message = "密码长度需在 8 到 128 位之间")
            String password
    ) {}

    public record PasswordLoginInput(
            @NotBlank @Size(max = 254)
            @Pattern(regexp = "(?i)^\\s*[a-z0-9][a-z0-9._+-]{0,63}@qq\\.com\\s*$", message = "请输入有效的 QQ 邮箱（@qq.com）")
            String email,
            @NotBlank @Size(min = 1, max = 128)
            String password
    ) {
        public String normalizedEmail() {
            return email.trim().toLowerCase();
        }
    }

    public record PasswordResetInput(
            @NotBlank @Size(max = 254)
            @Pattern(regexp = "(?i)^\\s*[a-z0-9][a-z0-9._+-]{0,63}@qq\\.com\\s*$", message = "请输入有效的 QQ 邮箱（@qq.com）")
            String email,
            @NotBlank @Pattern(regexp = "^[0-9]{6}$", message = "验证码必须为 6 位数字")
            String code,
            @NotBlank @Size(min = 8, max = 128, message = "密码长度需在 8 到 128 位之间")
            String password
    ) {
        public String normalizedEmail() {
            return email.trim().toLowerCase();
        }
    }

    public record ProfileInput(
            @NotBlank @Size(min = 1, max = 40, message = "昵称长度需在 1 到 40 位之间")
            String nickname
    ) {
        public String cleanNickname() {
            String trimmed = nickname.trim();
            if (trimmed.isEmpty() || trimmed.chars().anyMatch(c -> c < 32 || c == 127)) {
                throw new IllegalArgumentException("昵称不能为空或包含控制字符");
            }
            return trimmed;
        }
    }

    public record UserOutput(
            String id,
            String email,
            String nickname,
            boolean hasPassword,
            Instant createdAt,
            Instant updatedAt,
            Instant lastLoginAt
    ) {}

    public record MessageOutput(String message) {}

    public record CodeOutput(String message, int retryAfterSeconds) {}
}
