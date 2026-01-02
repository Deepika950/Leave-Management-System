from locust import HttpUser, task

class UserLoad(HttpUser):
    @task
    def home(self):
        self.client.get("/")
