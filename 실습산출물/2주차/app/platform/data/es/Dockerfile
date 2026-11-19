# Elasticsearch 8.15.3 + analysis-nori (W1-P4-01)
# 버전은 W1-P3-02 데이터설계서·es-index-kb.json 과 같게 고정한다(R-1).
# 빌드: docker build -t retail/es-nori:8.15.3 app/platform/data/es
# 클러스터로 반입: k3d image import retail/es-nori:8.15.3 -c retail
FROM docker.elastic.co/elasticsearch/elasticsearch:8.15.3

# 플러그인 버전은 ES 버전과 같아야 한다. --batch = 권한 확인 프롬프트 없이 설치
RUN bin/elasticsearch-plugin install --batch analysis-nori
