package com.moa.retail.catalog;

import org.springframework.boot.SpringApplication;

/** 로컬 실행용: Testcontainers PostgreSQL 로 앱을 띄운다(./gradlew bootTestRun). */
public class TestCatalogServiceApplication {

	public static void main(String[] args) {
		SpringApplication.from(CatalogServiceApplication::main).with(TestcontainersConfiguration.class).run(args);
	}

}
