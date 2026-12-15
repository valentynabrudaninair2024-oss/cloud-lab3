# cloud-lab3: збір даних IoT-датчиків на serverless AWS

**Автор:** Валентина Бруданіна
**Лабораторна робота №3**

Емулятор надсилає покази трьох датчиків (температура, вологість, освітленість) і знімки камери. API Gateway без жодного коду кладе покази в чергу SQS. Черга сама запускає Lambda `telemetry-worker`, яка перевіряє дані, переводить їх у базові одиниці й записує оброблені значення в Aurora PostgreSQL, а сирі повідомлення в DynamoDB. Знімок камера завантажує напряму в S3 за тимчасовим підписаним посиланням. Історію датчика повертає окрема функція `telemetry-history`.

Серверів і постійно запущених контейнерів немає: усе, крім емулятора, запускається подіями. Регіон — `eu-north-1`, як і в попередніх лабораторних.

```mermaid
flowchart LR
    E[Емулятор] -- POST /readings --> G[API Gateway]
    E -- POST /uploads --> G
    E -- PUT знімка --> S3[(S3 snapshots)]
    G -- SendMessage --> Q[SQS readings]
    Q -- після 3 невдач --> D[SQS DLQ]
    D -. аларм .-> SNS[SNS → email]
    Q --> W[Lambda worker]
    W --> A[(Aurora PostgreSQL)]
    W --> R[(DynamoDB raw)]
    W -. перевірка файла .-> S3
    G -- POST /uploads --> U[Lambda upload]
    U -. presigned PUT .-> S3
    C[Клієнт] -- GET /sensors/id/history --> G
    G --> H[Lambda history]
    H --> A
    H --> R
    H -. presigned GET .-> S3
```

## API

Базова адреса: `terraform output api_base_url` (вигляд `https://<id>.execute-api.eu-north-1.amazonaws.com/v1`).

| Метод і шлях | Що робить |
|---|---|
| `POST /v1/readings` | Приймає показ у чергу → `202`, некоректне тіло → `400` |
| `POST /v1/uploads` | Видає камері підписане посилання на завантаження знімка (діє 60 с) → `201` |
| `GET /v1/sensors/{sensor_id}/history?from=&to=&limit=&source=sql\|dynamodb` | Історія датчика, новіші першими; для камери з посиланням на знімок |

Усі запити потребують заголовка `x-api-key`. Ключ видає `terraform output -raw api_key`, у репозиторії його немає.

## Структура

| Шлях | Що там |
|---|---|
| `functions/worker.py` | Обробник черги: розбір, перевірка, запис у дві бази, часткові помилки пакета |
| `functions/rules.py` | Правила для кожного типу датчика: одиниці, межі, допустимий стрибок (без залежності від AWS) |
| `functions/history_api.py`, `upload_api.py` | Функції за API Gateway |
| `functions/storage_*.py` | Доступ до Aurora (IAM-токен + pg8000), DynamoDB і S3 |
| `functions/requirements.txt` | Драйвер PostgreSQL, ставиться в `functions/vendor` перед розгортанням |
| `functions/schema.sql` | Таблиця `readings` |
| `schema/` | JSON-схеми тіл запитів (їх використовують і API Gateway, і локальна заглушка) |
| `terraform/` | Уся інфраструктура: `api.tf`, `queue.tf`, `functions.tf`, `storage.tf`, `alarms.tf` |
| `emulator/` | Емулятор датчиків, `Dockerfile`, локальна заглушка API `mock_api.py` |
| `tests/` | Юніт-тести правил і допоміжних функцій |
| `docs/REPORT.md` | Звіт по завданнях лабораторної |

## Розгортання (Windows, PowerShell)

Потрібні Terraform ≥ 1.6, AWS CLI з налаштованим профілем (`aws configure`), Python 3 і Docker Desktop.

### 1. Створити базу (один раз, у консолі AWS)

Акаунт працює на AWS Free Plan, а там кластер Aurora можна створити лише в режимі **express configuration**. Terraform цього режиму не підтримує, тому базу створюю вручну:

1. Консоль AWS → **Aurora and RDS**, регіон **Europe (Stockholm) eu-north-1**.
2. На стартовій сторінці в блоці **Create with express configuration** натиснути **Create**.
3. **DB cluster identifier:** `telemetry-db`, решту залишити як є, натиснути **Create database**.

Кластер готовий за кілька секунд. Доступ до нього лише через IAM (користувач `postgres`), паролів немає.

### 2. Підготувати код функцій

Драйвер PostgreSQL і сертифікат RDS кладуться поруч із кодом Lambda (у git не потрапляють):

```powershell
pip install -r functions/requirements.txt -t functions/vendor
Invoke-WebRequest https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem -OutFile functions/vendor/rds-ca.pem
```

### 3. Розгорнути решту

```powershell
cd terraform
copy terraform.tfvars.example terraform.tfvars   # за бажанням вписати alert_email
terraform init
terraform apply
```

Якщо пошта вказана, AWS надішле лист для підтвердження підписки.

### Запуск емулятора

```powershell
cd ..\emulator
docker build -t telemetry-emulator .
$api = terraform -chdir=..\terraform output -raw api_base_url
$key = terraform -chdir=..\terraform output -raw api_key
docker run --rm -e API_URL=$api -e API_KEY=$key -e RUN_SECONDS=300 telemetry-emulator
```

### Перевірка історії

```powershell
$h = @{ "x-api-key" = $key }
Invoke-RestMethod -Headers $h "$api/sensors/kyiv-temp-1/history?limit=5"
Invoke-RestMethod -Headers $h "$api/sensors/kyiv-temp-1/history?limit=5&source=dynamodb"
Invoke-RestMethod -Headers $h "$api/sensors/kyiv-cam-1/history?limit=2"
```

### Тести

```powershell
pip install -r tests/requirements.txt
python -m pytest -v tests/
```

### Прибирання

```powershell
cd terraform
terraform destroy
```

Бакет S3 видаляється разом зі знімками (`force_destroy = true`). Кластер `telemetry-db` треба видалити вручну в консолі: **Aurora and RDS → Databases → telemetry-db → Actions → Delete**.

## Обмеження, щоб вкластися в безкоштовні ліміти

- Кожен датчик надсилає не частіше ніж раз на 20 мс, камера знімає раз на 10–30 с, емулятор сам зупиняється через `RUN_SECONDS`.
- Ключ емулятора обмежений 200 запитами за секунду (usage plan).
- Обробник черги працює щонайбільше у двох копіях; Aurora створена в безкоштовному режимі express configuration (serverless).
- Логи зберігаються 7 днів, сирі дані в DynamoDB і знімки в S3 — 30 днів (TTL і lifecycle).
