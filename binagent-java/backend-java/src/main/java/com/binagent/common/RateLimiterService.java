package com.binagent.common;

import com.binagent.config.BinAgentProperties;
import lombok.RequiredArgsConstructor;
import org.springframework.data.redis.RedisSystemException;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.core.script.DefaultRedisScript;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;

import java.util.List;

/**
 * Atomic per-user fixed-window rate limiter backed by Redis Lua script.
 */
@Service
@RequiredArgsConstructor
public class RateLimiterService {

    private static final DefaultRedisScript<Long> CHECK_SCRIPT = new DefaultRedisScript<>("""
            local key = KEYS[1]
            local current = tonumber(redis.call('GET', key) or '0')
            if current >= tonumber(ARGV[1]) then
                return math.max(1, redis.call('PTTL', key))
            end
            if current == 0 then
                redis.call('SET', key, 1, 'PX', ARGV[2])
            else
                redis.call('INCR', key)
            end
            return 0
            """, Long.class);

    private final StringRedisTemplate redisTemplate;
    private final BinAgentProperties properties;

    public void checkSubmitLimit(String userId) {
        if (!properties.getRateLimit().isEnabled()) {
            return;
        }
        try {
            Long waitMs = redisTemplate.execute(
                    CHECK_SCRIPT,
                    List.of("binagent:rate:submit:" + userId),
                    String.valueOf(properties.getRateLimit().getMaxRequests()),
                    String.valueOf(properties.getRateLimit().getWindowSeconds() * 1000L));
            if (waitMs != null && waitMs > 0) {
                int retryAfter = (int) Math.ceil(waitMs / 1000.0);
                throw new ApiException(HttpStatus.TOO_MANY_REQUESTS, "提交过于频繁，请稍后重试", retryAfter);
            }
        } catch (ApiException e) {
            throw e;
        } catch (RedisSystemException | IllegalStateException e) {
            throw new ApiException(HttpStatus.SERVICE_UNAVAILABLE, "提交暂不可用，请稍后重试");
        }
    }
}
