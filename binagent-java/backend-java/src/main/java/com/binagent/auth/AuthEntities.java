package com.binagent.auth;

import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;
import lombok.AllArgsConstructor;
import lombok.Builder;
import lombok.Data;
import lombok.NoArgsConstructor;

public final class AuthEntities {

    private AuthEntities() {}

    @Data @Builder @NoArgsConstructor @AllArgsConstructor
    @TableName("users")
    public static class User {
        @TableId
        private String id;
        private String email;
        private String nickname;
        private String passwordHash;
        private Long createdAt;
        private Long updatedAt;
        private Long lastLoginAt;
    }

    @Data @Builder @NoArgsConstructor @AllArgsConstructor
    @TableName("auth_sessions")
    public static class AuthSession {
        @TableId
        private String digest;
        private String userId;
        private Long createdAt;
        private Long expiresAt;
    }

    @Data @Builder @NoArgsConstructor @AllArgsConstructor
    @TableName("email_login_codes")
    public static class EmailCode {
        @TableId
        private String email;
        private String digest;
        private Long expiresAt;
        private Integer attempts;
        private Boolean consumed;
        private Long lastSentAt;
    }

    @Data @Builder @NoArgsConstructor @AllArgsConstructor
    @TableName("password_reset_codes")
    public static class PasswordResetCode {
        @TableId
        private String email;
        private String digest;
        private String passwordFingerprint;
        private Long expiresAt;
        private Integer attempts;
        private Boolean consumed;
        private Long lastSentAt;
    }

    @Data @Builder @NoArgsConstructor @AllArgsConstructor
    @TableName("auth_rate_limits")
    public static class RateLimit {
        @TableId
        private String key;
        private Integer count;
        private Long expiresAt;
    }
}
