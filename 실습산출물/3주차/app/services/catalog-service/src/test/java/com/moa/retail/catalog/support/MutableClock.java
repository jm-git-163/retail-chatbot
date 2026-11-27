package com.moa.retail.catalog.support;

import java.time.Clock;
import java.time.Instant;
import java.time.OffsetDateTime;
import java.time.ZoneId;

/** 테스트에서 "지금" 을 바꿀 수 있는 시계. */
public class MutableClock extends Clock {

	private volatile Instant instant;

	private final ZoneId zone;

	public MutableClock(Instant instant, ZoneId zone) {
		this.instant = instant;
		this.zone = zone;
	}

	public void set(Instant instant) {
		this.instant = instant;
	}

	public void set(String offsetDateTime) {
		this.instant = OffsetDateTime.parse(offsetDateTime).toInstant();
	}

	@Override
	public ZoneId getZone() {
		return this.zone;
	}

	@Override
	public Clock withZone(ZoneId zone) {
		return new MutableClock(this.instant, zone);
	}

	@Override
	public Instant instant() {
		return this.instant;
	}

}
