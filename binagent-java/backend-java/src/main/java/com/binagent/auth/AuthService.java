package com.binagent.auth;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.binagent.auth.AuthDtos.*;
import com.binagent.auth.AuthEntities.*;
import com.binagent.auth.AuthMappers.*;
import com.binagent.common.ApiException;
import com.binagent.common.CryptoUtils;
import com.binagent.config.BinAgentProperties;
import lombok.RequiredArgsConstructor;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.support.TransactionTemplate;

import java.time.Instant;
import java.util.UUID;

/**
 * Auth domain service. Expensive Argon2 password hashing runs strictly outside DB transactions.
 */
@Service
@RequiredArgsConstructor
public class AuthService {

    private final UserMapper userMapper;
    private final AuthSessionMapper sessionMapper;
    private final EmailCodeMapper emailCodeMapper;
    private final PasswordResetCodeMapper resetCodeMapper;
    private final RateLimitMapper rateLimitMapper;
    private final MailOutboxService mailService;
    private final TransactionTemplate tx;
    private final BinAgentProperties properties;

    public UserOutput toView(User user) {
        return new UserOutput(
                user.getId(),
                user.getEmail(),
                user.getNickname(),
                user.getPasswordHash() != null && !user.getPasswordHash().isEmpty(),
                Instant.ofEpochSecond(user.getCreatedAt()),
                Instant.ofEpochSecond(user.getUpdatedAt()),
                Instant.ofEpochSecond(user.getLastLoginAt())
        );
    }

    public User authenticateByToken(String rawToken, boolean requirePassword) {
        if (rawToken == null || rawToken.isBlank() || rawToken.length() > 128) {
            throw new ApiException(HttpStatus.UNAUTHORIZED, "请先登录");
        }
        AuthSession session = sessionMapper.selectById(CryptoUtils.sha256Hex(rawToken));
        long now = Instant.now().getEpochSecond();
        if (session == null || session.getExpiresAt() <= now) {
            throw new ApiException(HttpStatus.UNAUTHORIZED, "登录已过期，请重新登录");
        }
        User user = userMapper.selectById(session.getUserId());
        if (user == null) {
            throw new ApiException(HttpStatus.UNAUTHORIZED, "请重新登录");
        }
        if (requirePassword && (user.getPasswordHash() == null || user.getPasswordHash().isEmpty())) {
            throw new ApiException(HttpStatus.FORBIDDEN, "请先设置登录密码");
        }
        return user;
    }

    public CodeOutput sendEmailCode(String email, String clientIp) {
        long now = Instant.now().getEpochSecond();
        return tx.execute(status -> {
            emailCodeMapper.ensureRow(email);
            EmailCode record = emailCodeMapper.lockByEmail(email);
            long wait = checkRatePair("send", email, clientIp, now);
            if (wait > 0) {
                throw new ApiException(HttpStatus.TOO_MANY_REQUESTS, "操作过于频繁，请稍后重试", (int) wait);
            }
            User existing = userMapper.selectOne(new LambdaQueryWrapper<User>().eq(User::getEmail, email));
            if (existing != null && existing.getPasswordHash() != null) {
                throw new ApiException(HttpStatus.CONFLICT, "该邮箱已有账号，请使用密码登录");
            }
            if (record.getLastSentAt() != null && record.getLastSentAt() > 0 && now - record.getLastSentAt() < 60) {
                int remaining = (int) Math.max(1, 60 - (now - record.getLastSentAt()));
                throw new ApiException(HttpStatus.TOO_MANY_REQUESTS, "请在 " + remaining + " 秒后重试", remaining);
            }
            String code = CryptoUtils.randomSixDigitCode();
            while (CryptoUtils.constantTimeEquals(record.getDigest(), codeDigest(email, code))) {
                code = CryptoUtils.randomSixDigitCode();
            }
            mailService.sendCode(email, "BinAgent 注册验证码", "您的验证码为：" + code + "（5 分钟内有效）");
            record.setDigest(codeDigest(email, code));
            record.setExpiresAt(now + 300);
            record.setAttempts(5);
            record.setConsumed(false);
            record.setLastSentAt(now);
            emailCodeMapper.updateById(record);
            return new CodeOutput("注册验证码已发送，请检查收件箱与垃圾邮件", 60);
        });
    }

    public record LoginResult(UserOutput user, String sessionToken) {}

    public LoginResult loginWithEmailCode(LoginInput input, String clientIp, String previousToken) {
        String email = input.normalizedEmail();
        long now = Instant.now().getEpochSecond();
        // Commit failed attempt decrements even when throwing validation errors.
        ApiException[] deferredError = new ApiException[1];
        LoginResult result = tx.execute(status -> {
            emailCodeMapper.ensureRow(email);
            EmailCode record = emailCodeMapper.lockByEmail(email);
            long wait = checkRatePair("verify", email, clientIp, now);
            if (wait > 0) {
                deferredError[0] = new ApiException(HttpStatus.TOO_MANY_REQUESTS, "验证过于频繁，请稍后重试", (int) wait);
                return null;
            }
            User existing = userMapper.selectOne(new LambdaQueryWrapper<User>().eq(User::getEmail, email));
            if ((existing != null && existing.getPasswordHash() != null)
                    || Boolean.TRUE.equals(record.getConsumed())
                    || record.getExpiresAt() <= now
                    || record.getAttempts() <= 0) {
                deferredError[0] = new ApiException(HttpStatus.BAD_REQUEST, "验证码无效或已过期，请重新获取");
                return null;
            }
            if (!CryptoUtils.constantTimeEquals(record.getDigest(), codeDigest(email, input.code()))) {
                record.setAttempts(record.getAttempts() - 1);
                emailCodeMapper.updateById(record);
                deferredError[0] = new ApiException(HttpStatus.BAD_REQUEST, "验证码无效或已过期，请重新获取");
                return null;
            }
            record.setConsumed(true);
            emailCodeMapper.updateById(record);

            User user = existing;
            if (user == null) {
                user = User.builder()
                        .id(UUID.randomUUID().toString())
                        .email(email)
                        .nickname("新朋友")
                        .createdAt(now)
                        .updatedAt(now)
                        .lastLoginAt(now)
                        .build();
                userMapper.insert(user);
            } else {
                user.setLastLoginAt(now);
                userMapper.updateById(user);
            }
            String token = createSession(user.getId(), now, previousToken, false);
            return new LoginResult(toView(user), token);
        });
        if (deferredError[0] != null) throw deferredError[0];
        return result;
    }

    public LoginResult setupPassword(User currentUser, String rawPassword) {
        if (currentUser.getPasswordHash() != null) {
            throw new ApiException(HttpStatus.CONFLICT, "账号已经设置密码，请使用密码登录");
        }
        // Argon2 hashing outside transaction
        String encoded = CryptoUtils.hashPassword(rawPassword);
        long now = Instant.now().getEpochSecond();
        return tx.execute(status -> {
            emailCodeMapper.ensureRow(currentUser.getEmail());
            emailCodeMapper.lockByEmail(currentUser.getEmail());
            User locked = userMapper.lockById(currentUser.getId());
            if (locked == null) {
                throw new ApiException(HttpStatus.UNAUTHORIZED, "请重新登录");
            }
            if (locked.getPasswordHash() != null) {
                throw new ApiException(HttpStatus.CONFLICT, "账号已经设置密码，请使用密码登录");
            }
            locked.setPasswordHash(encoded);
            locked.setUpdatedAt(now);
            userMapper.updateById(locked);
            String token = createSession(locked.getId(), now, null, true);
            return new LoginResult(toView(locked), token);
        });
    }

    public LoginResult loginWithPassword(PasswordLoginInput input, String clientIp, String previousToken) {
        String email = input.normalizedEmail();
        long now = Instant.now().getEpochSecond();
        String storedHash = tx.execute(status -> {
            long wait = checkRatePair("password", email, clientIp, now);
            if (wait > 0) {
                throw new ApiException(HttpStatus.TOO_MANY_REQUESTS, "登录过于频繁，请稍后重试", (int) wait);
            }
            User user = userMapper.selectOne(new LambdaQueryWrapper<User>().eq(User::getEmail, email));
            return user == null ? null : user.getPasswordHash();
        });
        // Argon2 verification outside transaction
        if (!CryptoUtils.verifyPassword(storedHash, input.password())) {
            throw new ApiException(HttpStatus.UNAUTHORIZED, "邮箱或密码错误");
        }
        return tx.execute(status -> {
            emailCodeMapper.ensureRow(email);
            emailCodeMapper.lockByEmail(email);
            User user = userMapper.lockByEmail(email);
            if (user == null || !CryptoUtils.constantTimeEquals(user.getPasswordHash(), storedHash)) {
                throw new ApiException(HttpStatus.UNAUTHORIZED, "邮箱或密码错误");
            }
            user.setLastLoginAt(now);
            userMapper.updateById(user);
            String token = createSession(user.getId(), now, previousToken, false);
            return new LoginResult(toView(user), token);
        });
    }

    public void logout(String rawToken) {
        if (rawToken == null || rawToken.isBlank()) return;
        tx.executeWithoutResult(status -> sessionMapper.deleteById(CryptoUtils.sha256Hex(rawToken)));
    }

    public UserOutput updateNickname(String userId, String nickname) {
        long now = Instant.now().getEpochSecond();
        return tx.execute(status -> {
            User user = userMapper.lockById(userId);
            if (user == null) throw new ApiException(HttpStatus.UNAUTHORIZED, "请重新登录");
            user.setNickname(nickname);
            user.setUpdatedAt(now);
            userMapper.updateById(user);
            return toView(user);
        });
    }

    public CodeOutput sendResetCode(String email, String clientIp) {
        long now = Instant.now().getEpochSecond();
        return tx.execute(status -> {
            emailCodeMapper.ensureRow(email);
            EmailCode reg = emailCodeMapper.lockByEmail(email);
            long wait = checkRatePair("send", email, clientIp, now);
            if (wait > 0) {
                throw new ApiException(HttpStatus.TOO_MANY_REQUESTS, "操作过于频繁，请稍后重试", (int) wait);
            }
            User user = userMapper.selectOne(new LambdaQueryWrapper<User>().eq(User::getEmail, email));
            if (user == null || user.getPasswordHash() == null) {
                throw new ApiException(HttpStatus.NOT_FOUND, "该邮箱尚未完成注册，请先注册并设置密码");
            }
            PasswordResetCode record = resetCodeMapper.selectById(email);
            if (record != null && record.getLastSentAt() > 0 && now - record.getLastSentAt() < 60) {
                int remaining = (int) Math.max(1, 60 - (now - record.getLastSentAt()));
                throw new ApiException(HttpStatus.TOO_MANY_REQUESTS, "请在 " + remaining + " 秒后重试", remaining);
            }
            String code = CryptoUtils.randomSixDigitCode();
            while ((record != null && CryptoUtils.constantTimeEquals(record.getDigest(), resetDigest(email, code)))
                    || CryptoUtils.constantTimeEquals(reg.getDigest(), codeDigest(email, code))) {
                code = CryptoUtils.randomSixDigitCode();
            }
            mailService.sendCode(email, "BinAgent 重置密码验证码", "您的重置密码验证码为：" + code + "（5 分钟内有效）");
            boolean isNew = record == null;
            if (isNew) record = new PasswordResetCode();
            record.setEmail(email);
            record.setDigest(resetDigest(email, code));
            record.setPasswordFingerprint(CryptoUtils.sha256Hex(user.getPasswordHash()));
            record.setExpiresAt(now + 300);
            record.setLastSentAt(now);
            record.setAttempts(5);
            record.setConsumed(false);
            if (isNew) resetCodeMapper.insert(record);
            else resetCodeMapper.updateById(record);
            return new CodeOutput("重置密码验证码已发送，请检查收件箱与垃圾邮件", 60);
        });
    }

    public MessageOutput resetPassword(PasswordResetInput input, String clientIp) {
        String email = input.normalizedEmail();
        String candidate = resetDigest(email, input.code());
        ApiException[] deferred = new ApiException[1];
        String fingerprint = tx.execute(status -> {
            long now = Instant.now().getEpochSecond();
            emailCodeMapper.ensureRow(email);
            emailCodeMapper.lockByEmail(email);
            long wait = checkRatePair("reset-verify", email, clientIp, now);
            if (wait > 0) {
                deferred[0] = new ApiException(HttpStatus.TOO_MANY_REQUESTS, "验证过于频繁，请稍后重试", (int) wait);
                return null;
            }
            PasswordResetCode record = resetCodeMapper.selectById(email);
            User user = userMapper.selectOne(new LambdaQueryWrapper<User>().eq(User::getEmail, email));
            if (!isValidResetCode(record, user, candidate, now)) {
                if (record != null && !Boolean.TRUE.equals(record.getConsumed()) && record.getAttempts() > 0) {
                    record.setAttempts(record.getAttempts() - 1);
                    resetCodeMapper.updateById(record);
                }
                deferred[0] = new ApiException(HttpStatus.BAD_REQUEST, "验证码无效或已过期，请重新获取");
                return null;
            }
            return record.getPasswordFingerprint();
        });
        if (deferred[0] != null) throw deferred[0];

        // Expensive Argon2 outside DB transaction
        String encoded = CryptoUtils.hashPassword(input.password());

        tx.executeWithoutResult(status -> {
            emailCodeMapper.ensureRow(email);
            EmailCode reg = emailCodeMapper.lockByEmail(email);
            PasswordResetCode record = resetCodeMapper.selectById(email);
            User user = userMapper.lockByEmail(email);
            long now = Instant.now().getEpochSecond();
            if (!isValidResetCode(record, user, candidate, now)
                    || !CryptoUtils.constantTimeEquals(record.getPasswordFingerprint(), fingerprint)) {
                throw new ApiException(HttpStatus.BAD_REQUEST, "验证码无效或已过期，请重新获取");
            }
            record.setConsumed(true);
            resetCodeMapper.updateById(record);
            reg.setConsumed(true);
            emailCodeMapper.updateById(reg);
            user.setPasswordHash(encoded);
            user.setUpdatedAt(now);
            userMapper.updateById(user);
            sessionMapper.delete(new LambdaQueryWrapper<AuthSession>().eq(AuthSession::getUserId, user.getId()));
        });
        return new MessageOutput("密码已重置，请使用新密码登录");
    }

    private boolean isValidResetCode(PasswordResetCode record, User user, String candidate, long now) {
        return user != null && user.getPasswordHash() != null && record != null
                && !Boolean.TRUE.equals(record.getConsumed())
                && record.getExpiresAt() > now && record.getAttempts() > 0
                && CryptoUtils.constantTimeEquals(record.getPasswordFingerprint(), CryptoUtils.sha256Hex(user.getPasswordHash()))
                && CryptoUtils.constantTimeEquals(record.getDigest(), candidate);
    }

    private String createSession(String userId, long now, String previousToken, boolean revokeAll) {
        if (revokeAll) {
            sessionMapper.delete(new LambdaQueryWrapper<AuthSession>().eq(AuthSession::getUserId, userId));
        } else if (previousToken != null && !previousToken.isBlank()) {
            sessionMapper.deleteById(CryptoUtils.sha256Hex(previousToken));
        }
        String token = CryptoUtils.randomToken(32);
        sessionMapper.insert(AuthSession.builder()
                .digest(CryptoUtils.sha256Hex(token))
                .userId(userId)
                .createdAt(now)
                .expiresAt(now + properties.getSessionSeconds())
                .build());
        return token;
    }

    private long checkRatePair(String action, String email, String ip, long now) {
        int emailLimit = "send".equals(action) ? 5 : 20;
        int ipLimit = "send".equals(action) ? 20 : 60;
        long w1 = rateLimitMapper.incrementAndGetWait(
                CryptoUtils.hmacSha256Hex(properties.getSecretKey(), "rate", action + ":email", email), emailLimit, now);
        long w2 = rateLimitMapper.incrementAndGetWait(
                CryptoUtils.hmacSha256Hex(properties.getSecretKey(), "rate", action + ":ip", ip), ipLimit, now);
        return Math.max(w1, w2);
    }

    private String codeDigest(String email, String code) {
        return CryptoUtils.hmacSha256Hex(properties.getSecretKey(), "code", email, code);
    }

    private String resetDigest(String email, String code) {
        return CryptoUtils.hmacSha256Hex(properties.getSecretKey(), "password-reset", email, code);
    }
}
