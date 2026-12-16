package com.binagent.common;

import org.springframework.security.crypto.argon2.Argon2PasswordEncoder;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.security.SecureRandom;
import java.util.Base64;
import java.util.HexFormat;

/**
 * Cryptographic helpers kept strictly outside database transactions.
 */
public final class CryptoUtils {

    private static final SecureRandom RANDOM = new SecureRandom();
    private static final Argon2PasswordEncoder ARGON2 = Argon2PasswordEncoder.defaultsForSpringSecurity_v5_8();
    private static final String DUMMY_HASH = ARGON2.encode("dummy-timing-equalizer-secret");

    private CryptoUtils() {}

    public static String sha256Hex(String value) {
        return sha256Hex(value.getBytes(StandardCharsets.UTF_8));
    }

    public static String sha256Hex(byte[] bytes) {
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256").digest(bytes);
            return HexFormat.of().formatHex(digest);
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);
        }
    }

    public static String hmacSha256Hex(String secret, String... parts) {
        try {
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(secret.getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
            String joined = String.join("\u0000", parts);
            return HexFormat.of().formatHex(mac.doFinal(joined.getBytes(StandardCharsets.UTF_8)));
        } catch (Exception e) {
            throw new IllegalStateException("HMAC calculation failed", e);
        }
    }

    public static boolean constantTimeEquals(String a, String b) {
        if (a == null || b == null) return false;
        return MessageDigest.isEqual(a.getBytes(StandardCharsets.UTF_8), b.getBytes(StandardCharsets.UTF_8));
    }

    public static String hashPassword(String rawPassword) {
        return ARGON2.encode(rawPassword);
    }

    public static boolean verifyPassword(String encodedHash, String rawPassword) {
        // Always run Argon2 verification even when hash is missing to prevent timing side-channels.
        boolean matched = ARGON2.matches(rawPassword, encodedHash == null ? DUMMY_HASH : encodedHash);
        return encodedHash != null && matched;
    }

    public static String randomToken(int byteLen) {
        byte[] buf = new byte[byteLen];
        RANDOM.nextBytes(buf);
        return Base64.getUrlEncoder().withoutPadding().encodeToString(buf);
    }

    public static String randomSixDigitCode() {
        return String.format("%06d", RANDOM.nextInt(1_000_000));
    }

    public static String random61BitPositiveDecimal() {
        long val = (RANDOM.nextLong() & ((1L << 61) - 1));
        if (val == 0) val = 1;
        return Long.toString(val);
    }
}
