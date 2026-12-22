# Reading script

Read each answer as if you were in an interview, at your own speed and in your own way of speaking. Don't act and don't correct your accent: how you normally speak is what we need. If you slip, start that answer again.

Make one recording for each answer and name it by its number: `01.wav`, `02.wav`, and so on.

## Java backend developer

**01.** So basically, in my last project we were having around twelve microservices in Spring Boot, and each one was having its own PostgreSQL database. My role was mainly on the payment service, from design to deployment.

**02.** See, a HashMap is not thread safe. If two threads are writing at the same time, one update can get lost. So we use ConcurrentHashMap, which locks only one part of the table and not the whole thing.

**03.** We were using Hibernate, and there was an N plus one problem. For every order it was firing one more SQL query. I changed it to a join fetch, and the API came down from three seconds to two hundred milliseconds.

**04.** Kafka we used for the order events. If the consumer goes down, the messages stay in the topic, and when it comes back it continues from the last offset. For duplicates we kept an idempotency key in Redis.

**05.** For the REST API, GET should not change anything, and PUT is idempotent, means if you call it two times the result is the same. POST is not like that, so there we have to take care about retries.

**06.** Garbage collection is automatic in Java, but still you can have a memory leak. In our case one static list was holding all the sessions, so the heap was growing. I took a heap dump and found it from there.

**07.** I write unit tests in JUnit with Mockito for the dependencies. Around eighty percent coverage we were having, but honestly coverage is not everything. We also ran integration tests against a real PostgreSQL in Docker.

**08.** For login we used OAuth with JWT. The access token was valid for fifteen minutes only, and the refresh token was stored in an HTTP only cookie, so that JavaScript cannot read it and XSS cannot steal it.

## Python and data engineer

**09.** I am working in Python from last four years. First two years I was in Django, then we moved to FastAPI because we wanted async support, and the documentation comes automatically from the Pydantic models.

**10.** The GIL means only one thread can run Python code at a time. So for CPU heavy work threads will not help, you have to use multiprocessing. For network calls threads or asyncio is fine, because it is only waiting.

**11.** Our pipeline was in Airflow. Every night at two it was taking the data from MySQL, cleaning it with PySpark, and writing Parquet files to S3. If any task failed, it was retrying three times and then sending an alert on Slack.

**12.** To find the second highest salary, I will use DENSE_RANK in a window function, order by salary descending, and then take where the rank is two. With LIMIT and OFFSET also you can do, but duplicates will give a wrong answer.

**13.** An index is like the index of a book. It is a B-tree, so the search is O of log n and not a full table scan. But every insert becomes a little slow, so you should not put an index on each and every column.

**14.** In pandas I had a file of six GB and my laptop was having only eight GB of RAM. So I read it in chunks, and changed the data types from float sixty four to float thirty two. After that it was running without any issue.

**15.** Difference between a list and a tuple is, a list you can change and a tuple you cannot. That is why a tuple can be a key in a dictionary. Generators I use when the data is big, because yield gives one item at a time.

**16.** We deployed on AWS. The API was running in ECS behind a load balancer, the database was RDS, and the secrets were in Secrets Manager. The bill was going high, so we shifted the batch jobs to Lambda.

## Front-end developer

**17.** In React, when the state changes, the component renders again and React compares the new virtual DOM with the old one. Only the changed part goes to the real DOM. So keys are important in a list, and the index is not a good key.

**18.** I used useEffect for calling the API, but one mistake I did was, I forgot the dependency array. So it was going in an infinite loop. Then I learned to put the dependencies properly, and to cancel the request in the cleanup.

**19.** We migrated from JavaScript to TypeScript step by step. First we allowed any, then slowly we made it strict. Many bugs we caught in that time only, mostly undefined values coming from the backend.

**20.** For state management we were having Redux, but for a small application it is too much. Now for server data I use TanStack Query, and for the remaining things simple context is enough.

**21.** Next.js gives server side rendering, so the first page comes fast and SEO is also good. Our Largest Contentful Paint was four point five seconds, and we brought it down to two seconds by optimising the images.

**22.** Debounce means wait until the user stops typing, then call. Throttle means call at most one time in an interval. For the search box I used debounce with three hundred milliseconds.

**23.** CORS error comes because the browser is blocking the request to a different origin. It is not a problem of React. The backend has to send the Access-Control-Allow-Origin header, and for some requests an OPTIONS call goes first.

**24.** With GraphQL the client asks only for the fields it needs. But caching is more difficult than REST, and one bad query can bring the server down, so we put a limit on the query depth.

## DevOps engineer

**25.** Our CI/CD was in Jenkins. When somebody merges to main, it builds the Docker image, runs the tests, scans the image, and then deploys to Kubernetes with Helm. The full thing was taking around eleven minutes.

**26.** One day the pods were restarting again and again. With kubectl describe I saw OOMKilled, means the memory limit was too low. We checked in Grafana, the usage was five hundred and twelve MB, so we increased the limit to one GB.

**27.** Terraform keeps the state in a file. If two people apply together, the state can get corrupted. So we kept it in an S3 bucket with locking, and nobody was allowed to change anything by hand in the AWS console.

**28.** A Deployment is for stateless applications, any pod can go and come. A StatefulSet is for databases, there each pod has its own name and its own volume. For PostgreSQL we finally went with RDS only.

**29.** For monitoring we used Prometheus and Grafana. Alerts were on the error rate and the P ninety five latency, not on CPU, because high CPU is not always a problem for the user.

**30.** To make the Docker image small, I used a multi stage build. In the first stage we compile, and in the second only the binary goes, on top of Alpine. From one point two GB it came to ninety MB.

**31.** If the server is slow, first I check top and free, then df for the disk. One time the disk was full because of logs, so nginx was giving five hundred errors. After that we configured log rotation.

**32.** We did blue green deployment. The new version runs along with the old one, and the load balancer shifts the traffic. If something goes wrong, within one minute we can roll back. Downtime was almost zero.

## Machine learning and testing

**33.** Overfitting is when the model is remembering the training data and not learning. The training accuracy was ninety eight percent, but validation was only seventy six. I added dropout and more data, and it became better.

**34.** For a fraud data set accuracy is not useful, because only one percent is fraud. So we looked at precision and recall. The business wanted high recall, so we kept the threshold low, and XGBoost gave the best result.

**35.** In my final year project I used a CNN in PyTorch for finding diseases in paddy leaves. We collected around four thousand images from farmers near Thanjavur, and the F1 score was zero point nine one.

**36.** RAG means, first you search the documents by embeddings, then you give the matching parts to the LLM along with the question. We used pgvector with PostgreSQL, so there was no need for a separate vector database.

**37.** A transformer looks at all the words together with attention, and an LSTM goes one by one. Because of that it can train in parallel on a GPU. BERT is for understanding the text and GPT is for generating it.

**38.** I am from the testing side. We automated two hundred test cases in Selenium with TestNG, and used the page object model. Later we shifted to Playwright, because the waits are automatic and the tests are less flaky.

**39.** For each bug I write the steps, the expected result, the actual result and a screenshot in JIRA. Once a developer told me it is not reproducible, so I recorded the video, and it was a time zone issue.

**40.** My strength is, I don't leave a problem in the middle. In my last company there was a production issue at eleven in the night, and I was on the call till four in the morning with the team until we fixed the deadlock.
